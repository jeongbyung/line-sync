"""3라인 지그 AGV 공장의 CellSync 웹 브리지.

주문 가져오기·이벤트 전송·상태 전송은 셀 공장 브리지(bridge.WebBridge)를 그대로 쓰고, 다른 점만 여기 둔다.

- 라인이 모듈 랙을 슈퍼마켓에서 채울 때 웹의 배차 대기 1순위부터 랙에 싣는다 (랙 하나 = 차량 6대분).
  그래서 랙에 실린 웹 차량마다 DISPATCHED → AMR_ARRIVED → HANDOVER_DONE이 같은 AMR로 나간다.
- ST10에 도착하면 AT_STATION을 보내 품번을 확인한다. 불일치면 조립하지 않고 검사 공정에서 불량으로 뺀다.
- ST20에서 나사 7개(모듈 4 + 스피커 3)를 다 조이면 FASTENED를 보내고, 웹이 낸 체결 판정을 읽어 둔다.
  ST30 검사는 그 판정을 결과로 쓴다: '체결 재검토'면 불량 구역으로 뺀다. 카메라 영상을 분석하는 것은 아니다.
"""
from __future__ import annotations

import math
import time
import urllib.error

from .bridge import MODULE_PREFIX, WebBridge
from .line3 import (EMPTY_SLOT, FENCE_X, FG_SLOTS, KIND_KO, MARKET_X, NG_CAP, NG_POCKET, PALLET_CAP, PALLET_X, PALLET_Y,
                    RACK_CAP, RACK_DX, RACK_DX_ST00, RACK_KINDS, RACK_Y, SCREWS, ST, ST_NAME, ST_X, Factory)

PHASE = {"IDLE": "IDLE", "TO_RACK": "TO_PICKUP", "PICK_RACK": "LOADING", "TO_MARKET": "TO_PICKUP", "FILL": "LOADING",
         "TO_STATION": "TO_DROPOFF", "PLACE_RACK": "UNLOADING"}


WAIT_SEC = 8.0             # 웹 답을 기다리는 최대 시간. 배속과 상관없게 실제 시간으로 잰다


class LineBridge(WebBridge):
    def __init__(self, fac: Factory, *a, **kw):
        self.checked: dict[str, str] = {}          # 작업지시 → "ok" | "hold"
        self.verdicts: dict[str, str] = {}         # 작업지시 → "ok" | "ng" | "none"
        self.delivered: set[str] = set()           # 이전 실행이 이미 공정에 내려놓은 공급 작업
        self._asked: dict[tuple, float] = {}       # (무엇, 작업지시) → 처음 물어본 실제 시각
        super().__init__(fac, *a, **kw)
        fac.p.verdict_wait = math.inf              # 얼마나 기다릴지는 브리지가 정한다
        fac.web_part_check, fac.web_verdict = self._part_check, self._verdict

    # ---------- 끊긴 주문 이어받기 ----------
    def _find_orphans(self) -> list[dict]:
        """운반 중에 끊긴 작업 + 모듈은 내려놨지만 조립이 끝나지 않은 주문. 뒤쪽은 다시 랙에 실어 조립부터 잇는다."""
        out = super()._find_orphans()
        _, orders = self._request("GET", "/api/work-orders/")
        # 트림처럼 아직 안 온 다른 부품이 있으면 모듈을 받고도 상태가 '공급 요청'일 수 있어, 끝난 주문만 뺀다
        open_ = {w["code"] for w in orders if w.get("status") not in ("FASTENED", "REVIEW", "HOLD")}
        _, rows = self._request("GET", "/api/supply-tasks/?status=HANDED_OVER")
        for r in rows:
            if r["work_order"] not in open_ or not r["part_no"].startswith(MODULE_PREFIX):
                continue
            _, events = self._request("GET", f"/api/supply-tasks/{r['id']}/events/")
            disp = [e for e in events if e.get("event_type") == "DISPATCHED"]
            if disp and max(disp, key=lambda e: e.get("occurred_at", ""))["source"] == self.source:
                self.delivered.add(r["code"])
                out.append(r)
        return out

    def _on_event(self, e: dict) -> None:
        # 이미 '인계 완료'로 보고한 운반은 다시 보고하지 않는다 (웹 상태가 뒤로 가지 않게)
        if e.get("external_id") in self.delivered and e["type"] in ("DISPATCHED", "AMR_ARRIVED", "HANDOVER_DONE"):
            return
        super()._on_event(e)

    # ---------- 웹의 답 (전송 스레드) ----------
    def _after_post(self, event_type, wo) -> None:
        if event_type == "AT_STATION":
            self.checked[wo] = "hold" if wo in self.held else "ok"
        elif event_type == "FASTENED":
            try:
                _, d = self._request("GET", f"/api/work-orders/{wo}/")
                j = (d.get("fastening") or {}).get("judgement")
                self.verdicts[wo] = {"REVIEW": "ng", "OK": "ok", "RETIGHTEN": "ok"}.get(j, "none")
                self.log(f"[bridge] {wo} 체결 판정: {(d.get('fastening') or {}).get('judgement_label', '없음')}")
            except (urllib.error.URLError, OSError, ValueError) as e:
                self._error(f"verdict {wo}: {e}")

    # ---------- 공장이 묻는 것 (메인 루프) ----------
    def _part_check(self, u) -> str | None:
        wo = self.wo_of.get(u.external_id)
        return self.checked.get(wo) or ("ok" if self._too_late("part", wo) else None)

    def _too_late(self, what: str, wo) -> bool:
        return time.monotonic() - self._asked.setdefault((what, wo), time.monotonic()) > WAIT_SEC

    def _verdict(self, u) -> str | None:
        wo = self.wo_of.get(u.external_id)
        if wo in self.held:                        # 품번 확인 답이 늦어 이미 조립한 차량도 여기서 걸러 낸다
            self.prod.fault[u.vehicle] = "품번 불일치"
            return "ng"
        return self.verdicts.get(wo) or ("none" if self._too_late("verdict", wo) else None)

    # ---------- 웹 지도 ----------
    def layout_payload(self) -> dict:
        lines, nodes, links = [], [], []
        for ln in self.prod.lines:
            oy = ln.oy
            stations = []
            for s in ST:
                nid = f"L{ln.k}_{s}"
                nodes.append({"id": nid, "x": ST_X[s], "y": oy, "kind": "station"})
                stations.append({"id": s, "node": nid, "name": ST_NAME[s], "x": ST_X[s], "y": oy})
            links += [[a["node"], b["node"], 1] for a, b in zip(stations, stations[1:])]
            racks = [{"st": st, "slot": i, "kind": kind, "name": KIND_KO[kind], "cap": RACK_CAP[kind],
                      "x": ST_X[st] + (RACK_DX_ST00 if st == "ST00" else RACK_DX)[i], "y": oy + RACK_Y}
                     for st, kind in RACK_KINDS.items() for i in (0, 1)]
            lines.append({"k": ln.k, "stations": stations, "racks": racks,
                          "agv_loop": [[x, y] for x, y in ln.agv_ring.pts], "amr_loop": [[x, y] for x, y in ln.amr_ring.pts],
                          "market": [{"kind": k, "name": KIND_KO[k], "x": x, "y": oy + 8.65} for k, x in MARKET_X.items()],
                          "ng": {"x": NG_POCKET[0], "y": oy + NG_POCKET[1], "cap": NG_CAP},
                          "pallets": [{"x": PALLET_X, "y": oy + y, "cap": PALLET_CAP} for y in PALLET_Y],
                          "fg": [{"x": x, "y": oy + y} for x, y in FG_SLOTS],
                          "empty": {"x": EMPTY_SLOT[0], "y": oy + EMPTY_SLOT[1]},
                          "fork_zone": [FENCE_X, oy - 5.4, 50.0, oy + 8.0]})
        return {"name": "3라인 지그 AGV 공장", "kind": "line3", "nodes": nodes, "links": links, "cells": [], "lines": lines,
                "bounds": [-7.5, -6.5, 50.5, self.prod.lines[-1].oy + 10.0]}

    def state_payload(self) -> dict:
        robots, lines = [], []
        for ln in self.prod.lines:
            for v in (*ln.agvs, *ln.amrs, ln.fork):
                r = {"id": v.id, "type": v.kind, "line": ln.k, "x": round(v.x, 2), "y": round(v.y, 2), "yaw": round(v.yaw, 2),
                     "phase": v.phase, "broken": False, "loaded": False, "ext": None, "vehicle": None, "car_type": None,
                     "kind": None}
                if v.kind == "agv":
                    r.update(loaded=bool(v.parts), at=v.at)
                    if v.unit:
                        r.update(vehicle=v.unit.vehicle, car_type=v.unit.car_type, ext=v.unit.external_id)
                elif v.kind == "amr":
                    ext = [u.external_id for u in ln._jis_units(v.rack) if u.external_id] if v.rack else []
                    r.update(phase=PHASE.get(v.phase, v.phase), loaded=v.rack is not None, kind=v.job.kind if v.job else None,
                             ext=ext[0] if ext else None, exts=ext)
                else:
                    r.update(loaded=v.load is not None, kind=v.load[0] if v.load else None)
                robots.append(r)
            stations = []
            for s in ST:
                st = ln.st[s]
                u = st.agv.unit if st.agv is not None else None
                stations.append({"id": s, "state": st.state, "done": st.done, "vehicle": u.vehicle if u else None,
                                 "car_type": u.car_type if u else None, "ext": u.external_id if u else None})
            left = ln.screws_left()
            on_amr = {u.external_id for a in ln.amrs if a.rack for u in ln._jis_units(a.rack)}
            last = {**ln.last, "t": round(ln.last["t"], 1)} if ln.last else None
            lines.append({"k": ln.k, "finished": ln.finished, "stations": stations,
                          "racks": [{"st": st, "slot": i, "level": rk.level, "present": rk.present}
                                    for (st, i), rk in ln.racks.items()],
                          "next": [u.vehicle for u in ln.plan][:6],
                          # 모듈이 공정 옆 랙까지 와서 패널 투입 차례를 기다리는 웹 주문 (AMR 위에 있는 것은 차량 쪽에 나온다)
                          "waiting": [{"ext": u.external_id, "vehicle": u.vehicle} for u in ln.plan
                                      if u.external_id and u.external_id not in on_amr],
                          "screws": {"count": left, "units": left // sum(SCREWS.values())},
                          "inspect": last, "ng_total": ln.ng_total,
                          "ng": [{"vehicle": d["unit"].vehicle, "reason": d["reason"], "ext": d["unit"].external_id} for d in ln.ng],
                          "pallets": [len(p.items) if p.present else None for p in ln.pallets],
                          "fg": [len(d) for d in ln.stored], "shipped": ln.shipped})
        return {"t": round(self.o.now, 1), "kind": "line3", "robots": robots, "cells": [], "lines": lines, "deadlocks": 0,
                "source": self.source}


assert math.isclose(sum(SCREWS.values()), 9)
