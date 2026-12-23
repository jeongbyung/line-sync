"""3라인 지그 AGV 공장의 LineSync 웹 브리지.

주문 가져오기·이벤트 전송·상태 전송은 셀 공장 브리지(bridge.WebBridge)를 그대로 쓰고, 다른 점만 여기 둔다.

- 라인이 모듈 랙을 슈퍼마켓에서 채울 때 웹의 배차 대기 1순위부터 랙에 싣는다 (랙 하나 = 차량 6대분).
  그래서 랙에 실린 웹 차량마다 DISPATCHED → AMR_ARRIVED → HANDOVER_DONE이 같은 AMR로 나간다.
- ST10에 도착하면 AT_STATION을 보내 품번을 확인한다. 불일치면 조립하지 않고 검사 공정에서 불량으로 뺀다.
- ST20에서 나사 7개(모듈 4 + 스피커 3)를 다 조이면 FASTENED를 보내고, 웹이 낸 체결 판정을 읽어 둔다.
  ST30 검사는 그 판정을 결과로 쓴다: '체결 재검토'이거나 판정을 받지 못하면 불량 구역으로 뺀다. 카메라 영상을 분석하는 것은 아니다.
- 공급 AMR이 고장 나면 웹에 등록하고, 관제자가 내린 조치(원격 재시도·현장 출동)를 가져와 실행한 뒤 결과를 돌려준다.
  웹이 이 PC로 접속할 필요가 없다. HTTP는 전용 스레드가, 공장에 내리는 명령은 메인 루프(tick)가 맡는다.
"""
from __future__ import annotations

import math
import queue
import threading
import time
import urllib.error

from .bridge import MODULE_PREFIX, WebBridge
from .line3 import (EMPTY_SLOT, FENCE_X, FG_SLOTS, KIND_KO, MARKET_X, NG_CAP, NG_POCKET, PALLET_CAP, PALLET_X, PALLET_Y,
                    RACK_CAP, RACK_DX, RACK_DX_ST00, RACK_KINDS, RACK_Y, SCREWS, SERVICE, SERVICE_IN, SERVICE_Y, SPARE_BAY, ST, ST_NAME,
                    ST_X, Factory)

PHASE = {"IDLE": "IDLE", "TO_RACK": "TO_PICKUP", "PICK_RACK": "TO_PICKUP", "TO_BACK": "TO_PICKUP", "DROP_EMPTY": "SWAP",
         "TO_OUT": "SWAP", "TAKE_FULL": "SWAP", "TO_MARKET": "TO_PICKUP", "FILL": "LOADING", "TO_STATION": "TO_DROPOFF",
         "PLACE_RACK": "UNLOADING", "EVAC": "SERVICE", "SERVICE": "SERVICE", "JOIN": "SPARE"}


WAIT_SEC = 8.0             # 웹 답을 기다리는 최대 시간. 배속과 상관없게 실제 시간으로 잰다


class LineBridge(WebBridge):
    def __init__(self, fac: Factory, *a, **kw):
        self.checked: dict[str, str] = {}          # 작업지시 → "ok" | "hold"
        self.verdicts: dict[str, str] = {}         # 작업지시 → "ok" | "ng" | "none"
        self.delivered: set[str] = set()           # 이전 실행이 이미 공정에 내려놓은 공급 작업
        self._asked: dict[tuple, float] = {}       # (무엇, 작업지시) → 처음 물어본 실제 시각
        self.run = f"{int(time.time())}"           # 실행마다 고장 번호가 겹치지 않게
        self._inc_out: queue.Queue = queue.Queue()         # 웹으로 보낼 고장 소식 (순서대로)
        self._commands: queue.Queue = queue.Queue()        # 메인 루프가 실행할 웹의 조치
        self._inc_id: dict[int, int] = {}          # 고장 번호 → 웹의 고장 id
        self._doing: dict[int, int] = {}           # 고장 번호 → 실행 중인 웹의 조치 id
        self._demo_seen: set[int] | None = None
        super().__init__(fac, *a, **kw)
        self._threads.append(threading.Thread(target=self._incident_loop, daemon=True))
        self._threads[-1].start()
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
        if "fault" in e:
            self._on_fault(e)
            return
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
                self.verdicts[wo] = {"REVIEW": "ng", "NG": "ng", "OK": "ok", "RETIGHTEN": "ok"}.get(j, "none")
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

    # ---------- AMR 고장: 메인 루프 쪽 ----------
    def _on_fault(self, e: dict) -> None:
        """고장 이벤트를 웹에 보낼 내용으로 바꿔 줄 세운다."""
        n = e["fault"]
        ft = self.prod.faults[n - 1]
        if e["type"] == "AMR_DOWN":
            self._inc_out.put(("new", n, {
                "sim_key": f"{self.source}-{self.run}-{n}", "source": self.source, "line": ft.line, "amr_id": ft.robot,
                "code": ft.code, "title": ft.name, "level": ft.level, "loaded": ft.loaded, "state": "down"}))
            return
        body = {"state": ft.state, "max_blocked": ft.max_blocked, "status": "OPEN" if ft.state == "down" else "ACTING"}
        if ft.first_action is not None:
            body["response_sec"] = round(ft.first_action, 1)
        if ft.stop_sec is not None:
            body["stop_sec"] = round(ft.stop_sec, 1)
        if ft.state == "done":
            body.update(status="RESOLVED", total_sec=e["total_sec"], resolution=ft.resolution)
        act = self._doing.get(n)
        if act is not None and (ft.state == "done" or e.get("result") == "failed"):
            ok = ft.state == "done"
            self._inc_out.put(("act", act, {"status": "SUCCEEDED" if ok else "FAILED",
                                            "detail": "" if ok else "재시도했지만 움직이지 않습니다. 현장 확인이 필요합니다"}))
            del self._doing[n]
        self._inc_out.put(("set", n, body))

    def tick(self) -> None:
        while not self._commands.empty():
            cmd = self._commands.get()
            if cmd[0] == "demo":
                _, line, code = cmd
                ok = 1 <= line <= len(self.prod.lines) and self.prod.fault_now(line, code)
                self.log(f"[bridge] 시연용 고장 라인 {line} {code}: {ok.robot if ok else '낼 수 있는 AMR 없음'}")
                continue
            _, act, n, kind = cmd
            ft = self.prod.faults[n - 1]
            ln, a = self.prod.amr(ft.robot)
            self._doing[n] = act
            why = ln.act(a, kind) if a.fault is ft else "이미 끝난 고장입니다"
            if why:
                del self._doing[n]
            self._inc_out.put(("act", act, {"status": "FAILED", "detail": why} if why else {"status": "RUNNING"}))
            self.log(f"[bridge] {ft.robot} 조치 {kind}: {why or '실행'}")
        super().tick()

    # ---------- AMR 고장: 전용 스레드 ----------
    def _incident_loop(self) -> None:
        """줄 선 소식을 순서대로 보내고, 웹에 새 조치·시연 요청이 있는지 본다."""
        self._try(self._close_leftovers)
        item, last = None, 0.0
        while not self._stop.is_set():
            if item is None:
                try:
                    item = self._inc_out.get(timeout=0.2)
                except queue.Empty:
                    pass
            if item is not None:
                if self._try(self._send_incident, *item):
                    item = None
                else:
                    self._stop.wait(1.0)             # 웹이 꺼져 있으면 같은 것을 다시 보낸다
                continue
            if time.monotonic() - last >= 0.5:
                last = time.monotonic()
                self._try(self._poll_incidents)

    def _try(self, fn, *args) -> bool:
        """성공했거나 다시 해도 소용없으면(4xx) True."""
        try:
            fn(*args)
            return True
        except urllib.error.HTTPError as e:
            self._error(f"incident {fn.__name__} → {e.code}")
            return e.code < 500
        except (urllib.error.URLError, OSError, ValueError) as e:
            self._error(f"incident {fn.__name__}: {e}")
            return False

    def _close_leftovers(self) -> None:
        """지난 실행이 끝내지 못한 고장은 기록만 남기고 닫는다."""
        _, rows = self._request("GET", "/api/incidents/?status=active")
        for r in rows or []:
            if r["source"] == self.source and not r["sim_key"].startswith(f"{self.source}-{self.run}-"):
                self._request("PATCH", f"/api/incidents/{r['id']}/", {"status": "CLOSED", "resolution": "시뮬레이션이 다시 시작됨"})

    def _send_incident(self, what: str, key: int, body: dict) -> None:
        if what == "new":
            _, r = self._request("POST", "/api/incidents/", body)
            self._inc_id[key] = r["id"]
        elif what == "act":
            self._request("PATCH", f"/api/incident-actions/{key}/", body)
        elif key in self._inc_id:
            self._request("PATCH", f"/api/incidents/{self._inc_id[key]}/", body)

    def _poll_incidents(self) -> None:
        if self._inc_id:
            _, rows = self._request("GET", "/api/incident-actions/?status=PENDING")
            mine = {v: k for k, v in self._inc_id.items()}
            for r in rows or []:
                if r["incident"] in mine and r["id"] not in self.claimed:
                    self.claimed.add(r["id"])
                    self._commands.put(("act", r["id"], mine[r["incident"]], r["kind"]))
        _, rows = self._request("GET", "/api/sim/faults/")
        ids = {r["id"] for r in rows or []}
        if self._demo_seen is not None:              # 켜지기 전에 눌러 둔 요청은 무시한다
            for r in rows or []:
                if r["id"] not in self._demo_seen:
                    self._commands.put(("demo", r["line"], r["code"]))
        self._demo_seen = (self._demo_seen or set()) | ids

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
                          "service": [{"x": x + SERVICE_IN * math.cos(yaw), "y": oy + SERVICE_Y, "name": "예비" if k == SPARE_BAY else "AS 대기"}
                                      for k, (x, yaw) in SERVICE.items()],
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
                    ft = v.fault
                    if ft is not None:
                        now = self.o.now
                        r.update(broken=True, fault={
                            "id": self._inc_id.get(ft.id), "state": ft.state, "level": ft.level, "title": ft.name,
                            "sec": round(now - ft.t0), "stopped": ft.stop_sec is None, "blocked": ln.blocked_by(v),
                            "shortage": ln.shortage(), "auto_sec": max(0, round(self.prod.p.amr_mttr - (now - ft.t0)))})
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
            w = ln.worker
            lines.append({"k": ln.k, "finished": ln.finished, "stations": stations,
                          # 예비 AMR: ready(대기) | used(투입됨) | none(없음), 작업자: 통로에 나와 있으면 out
                          "spare": "none" if ln.spare is None else "ready" if ln.spare.phase == "SPARE" else "used",
                          "drive_down": ln.drive_down,
                          "worker": {"x": round(w.x, 2), "y": round(w.y, 2), "out": w.out, "mode": w.mode},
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
