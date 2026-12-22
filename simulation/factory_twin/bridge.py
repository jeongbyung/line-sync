"""LineSync 웹 연동 브리지.

웹(Django)이 MES 역할을 한다: 작업지시와 공급 요청(SupplyTask)을 만들고 우선순위를 정한다.
시뮬레이션은 관제 시스템 역할을 한다: 어느 셀이든 다음에 만들 차량이 필요해지면 웹의 배차 대기 1순위를
그 셀에 맡기고, 그 차의 도어와 모듈을 운반하면서 진행 이벤트를 웹에 돌려준다. 대기 작업이 없으면 셀은
시뮬레이션 자체 차량(S001…)을 만든다. cell을 주면 웹 차량은 그 셀에서만 만든다.

    웹 → 시뮬:  GET  /api/supply-tasks/?status=PENDING&sort=slack   (가져가기 방식, 웹 코드 수정 없음)
    시뮬 → 웹:  POST /api/supply-tasks/<id>/events/   DISPATCHED · AMR_ARRIVED · HANDOVER_DONE
               POST /api/work-orders/<code>/events/   AT_STATION(조립 시작) · FASTENED(조립 완료)

시작할 때 이전 실행이 운반 중에 꺼져 웹에 '운반 중'(DISPATCHED·ARRIVED)으로 남은 작업 중
이 브리지(source)가 배차한 것을 찾아 대기 작업보다 먼저 다시 운반한다 (웹 mock이 배차한 건 건드리지 않음).
같은 source로 시뮬을 동시에 두 개 돌리면 서로의 작업을 가져갈 수 있으니 한 번에 하나만 돌린다.

웹 2D 지도용 상태: 시작할 때 레이아웃(노드·통로·셀)을 POST /api/sim/layout/ 으로 한 번 보내고,
state_sec(기본 0.5초, 실제 시간)마다 AMR 위치·자세·단계·작업과 셀 상태를 POST /api/sim/state/ 로 보낸다.
상태는 최신 것만 보낸다(웹이 느려도 밀리지 않음).

AT_STATION 응답에 hold_reason이 있으면(품번 불일치) 그 작업지시는 FASTENED를 보내지 않고, 시뮬레이션도
그 대수를 체결하지 않는다(모듈은 불량 상자로, 빈 도어는 보류 구역으로).
HTTP는 백그라운드 스레드에서 처리해서 시뮬레이션 루프를 막지 않는다. 웹이 꺼져 있어도 공장은 그대로 돈다.
"""
from __future__ import annotations

import json
import math
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .production import AREA_LABEL, Unit

# 관제가 운반하는 품번 (도어 모듈). 도어 트림(TR)은 공정 앞 재고로 쓰므로 운반하지 않는다.
MODULE_PREFIX = "DM"


def load_env(path: str | Path) -> dict:
    env = {}
    p = Path(path)
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def web_env(path: str | Path) -> dict:
    """웹 주소와 토큰: 환경 변수가 .env보다 먼저. 이름을 바꾸기 전의 CELLSYNC_* 도 LINESYNC_* 로 읽는다."""
    out = {}
    for src in (load_env(path), os.environ):
        for old in ("CELLSYNC_", "LINESYNC_"):
            out.update({"LINESYNC_" + k[len(old):]: v for k, v in src.items() if k.startswith(old)})
    return out


@dataclass
class BridgeStats:
    claimed: int = 0
    posted: int = 0
    failed: int = 0
    held: int = 0
    resumed: int = 0
    states: int = 0
    last_error: str = ""
    sent: dict = field(default_factory=dict)


class WebBridge:
    LAYOUT_SEC = 15.0

    def __init__(self, prod, base_url: str, token: str, cell: int | None = None, poll_sec: float = 2.0,
                 source: str = "isaac", timeout: float = 3.0, log=print, state_sec: float = 0.5):
        self.prod, self.o = prod, prod.o
        self.base = base_url.rstrip("/")
        self.token, self.cell, self.poll_sec, self.source, self.timeout = token, cell, poll_sec, source, timeout
        self.log = log
        self.stats = BridgeStats()
        self.wo_of: dict[str, str] = {}          # "ST-9" → "WO-026"
        self.claimed: set[str] = set()
        self.held: set[str] = set()              # 품번 불일치로 HOLD된 작업지시
        self._pending: list[dict] = []
        self._resume: list[dict] = []            # 이전 실행이 남긴 운반 중 작업 (먼저 처리)
        self.resume_ready = threading.Event()
        self._lock = threading.Lock()
        self._outbox: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self.state_sec = state_sec
        self._state_slot: dict | None = None      # 보낼 최신 상태 (덮어씀)
        self._state_cv = threading.Condition()
        self._last_state = 0.0
        self._heading: dict[str, tuple] = {}       # 자세를 모르는 로봇(2D)은 이동 방향으로
        prod.unit_source = self.next_unit
        prod.hold_check = self.is_held        # HOLD된 대수는 생산·연출에서 체결하지 않는다
        self.o.bus.subscribe(self._on_event)
        self._threads = [threading.Thread(target=self._poll_loop, daemon=True),
                         threading.Thread(target=self._send_loop, daemon=True),
                         threading.Thread(target=self._state_loop, daemon=True)]
        for t in self._threads:
            t.start()

    @classmethod
    def from_env(cls, prod, env_path: str | Path, **kw) -> "WebBridge":
        env = web_env(env_path)
        if not env.get("LINESYNC_TOKEN"):
            raise RuntimeError(f"LINESYNC_TOKEN이 없습니다 ({env_path}). backend에서 manage.py bridge_token 실행")
        return cls(prod, env.get("LINESYNC_URL", "http://127.0.0.1:8000"), env["LINESYNC_TOKEN"], **kw)

    # ---------------- HTTP ----------------
    def _request(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Authorization": f"Token {self.token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return r.status, json.loads(r.read() or b"null")

    def _find_orphans(self) -> list[dict]:
        """웹에 '운반 중'으로 남았는데 마지막 배차가 이 브리지(source)였던 작업."""
        out = []
        for st in ("DISPATCHED", "ARRIVED"):
            _, rows = self._request("GET", f"/api/supply-tasks/?status={st}")
            for r in rows:
                _, events = self._request("GET", f"/api/supply-tasks/{r['id']}/events/")
                disp = [e for e in events if e.get("event_type") == "DISPATCHED"]
                if disp and max(disp, key=lambda e: e.get("occurred_at", ""))["source"] == self.source:
                    out.append(r)
        out.sort(key=lambda r: (-r.get("priority_boost", 0), r.get("slack_sec", 0)))
        return out

    def _poll_loop(self) -> None:
        while not self._stop.is_set() and not self.resume_ready.is_set():
            try:
                orphans = self._find_orphans()
                with self._lock:
                    self._resume = orphans
                if orphans:
                    self.log(f"[bridge] 이전 실행이 남긴 운반 중 작업 {len(orphans)}건 이어받음: "
                             + ", ".join(r["code"] for r in orphans))
                self.resume_ready.set()
            except (urllib.error.URLError, OSError, ValueError) as e:
                self._error(f"resume: {e}")
                self._stop.wait(self.poll_sec)
        while not self._stop.is_set():
            try:
                _, rows = self._request("GET", "/api/supply-tasks/?status=PENDING&sort=slack")
                # 웹과 같은 순서: 수동 가산이 큰 것 먼저, 그다음 납기 여유가 작은 것 먼저
                rows.sort(key=lambda r: (-r.get("priority_boost", 0), r.get("slack_sec", 0)))
                with self._lock:
                    self._pending = rows
            except (urllib.error.URLError, OSError, ValueError) as e:
                self._error(f"poll: {e}")
            self._stop.wait(self.poll_sec)

    def _send_loop(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._outbox.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                break
            path, body, wo = item
            if wo is not None and body["event_type"] == "FASTENED" and wo in self.held:
                self.log(f"[bridge] {wo} HOLD → FASTENED 생략")
                continue
            for attempt in range(3):
                try:
                    status, resp = self._request("POST", path, body)
                    self.stats.posted += 1
                    self.stats.sent[body["event_type"]] = self.stats.sent.get(body["event_type"], 0) + 1
                    hold = (resp or {}).get("payload", {}).get("hold_reason")
                    if body["event_type"] == "AT_STATION" and hold:
                        self.held.add(wo)
                        self.stats.held += 1
                        self.log(f"[bridge] {wo} HOLD: {hold}")
                    self._after_post(body["event_type"], wo)
                    break
                except urllib.error.HTTPError as e:      # 4xx는 다시 보내도 같다
                    self._error(f"{path} {body['event_type']} → {e.code} {e.read()[:200]!r}")
                    if e.code < 500:
                        break
                except (urllib.error.URLError, OSError) as e:
                    self._error(f"{path} {body['event_type']}: {e}")
                time.sleep(0.5 * (attempt + 1))

    def _after_post(self, event_type: str, wo: str | None) -> None:
        """이벤트를 웹이 받은 뒤 할 일 (전송 스레드에서 부른다). 3라인 브리지가 판정을 읽어 올 때 쓴다."""

    def _error(self, msg: str) -> None:
        self.stats.failed += 1
        if msg != self.stats.last_error:
            self.log(f"[bridge] {msg}")
        self.stats.last_error = msg

    def close(self, wait: float = 5.0) -> None:
        """남은 이벤트를 보내고 멈춘다."""
        deadline = time.time() + wait
        while not self._outbox.empty() and time.time() < deadline:
            time.sleep(0.05)
        self._stop.set()
        self._outbox.put(None)
        with self._state_cv:
            self._state_cv.notify_all()

    # ---------------- 웹 2D 지도 ----------------
    def layout_payload(self) -> dict:
        L = self.o.layout
        raw = L.raw
        nodes = [{"id": n, "x": v["pos"][0], "y": v["pos"][1], "kind": v.get("kind", "lane")}
                 for n, v in raw["nodes"].items()]
        links = [[a, b, 1] for a, b in raw.get("oneway", [])] + [[a, b, 0] for a, b in raw.get("edges", [])]
        meta = raw.get("factory", {})
        cells = [{"k": c["id"], "in": c["in"], "out": c["out"]} for c in meta.get("cells", [])]
        return {"name": raw.get("name", ""), "nodes": nodes, "links": links, "cells": cells,
                "warehouses": meta.get("warehouses", {}), "fg": meta.get("fg", []), "labels": AREA_LABEL}

    def state_payload(self) -> dict:
        robots = []
        for rid, a in sorted(self.o.agents.items()):
            x, y = a.robot.position()
            if hasattr(a.robot, "heading"):
                yaw = a.robot.heading()
            else:
                px, py, yaw = self._heading.get(rid, (x, y, 0.0))
                if math.hypot(x - px, y - py) > 0.02:
                    yaw = math.atan2(y - py, x - px)
                self._heading[rid] = (x, y, yaw)
            t = a.task
            robots.append({"id": rid, "x": round(x, 2), "y": round(y, 2), "yaw": round(yaw, 2),
                           "phase": a.phase.value, "battery": round(a.battery),
                           "broken": bool(getattr(a.robot, "broken", False)),
                           "task": t.id if t else None, "kind": t.kind if t else None,
                           "loaded": bool(t and t.state.value in ("LOADED", "AT_STATION")),
                           "ext": t.external_id if t else None,
                           "vehicle": t.vehicle if t else None, "car_type": t.car_type if t else None,
                           "goal": a.goal})
        cells = []
        for c in self.prod.cells:
            if c.busy_until >= 0:
                st = "busy"
            elif getattr(c, "out_waiting", 0) >= getattr(self.prod.p, "out_cap", 99):
                st = "blocked"
            else:
                st = "starved"
            u = c.current
            cells.append({"k": c.k, "state": st, "made": c.produced, "held": c.held,
                          "vehicle": u.vehicle if u else None, "car_type": u.car_type if u else None,
                          "ext": u.external_id if u else None, "next": [p.vehicle for p in c.plan],
                          "screws": self.prod.screw_state(c)})
        return {"t": round(self.o.now, 1), "robots": robots, "cells": cells, "deadlocks": self.o.deadlocks,
                "source": self.source}

    def _publish_state(self) -> None:
        now = time.monotonic()
        if now - self._last_state < self.state_sec:
            return
        self._last_state = now
        snap = self.state_payload()
        with self._state_cv:
            self._state_slot = snap
            self._state_cv.notify()

    def _state_loop(self) -> None:
        layout_at = -1e9                          # 배치도를 마지막으로 보낸 시각
        while not self._stop.is_set():
            # 웹 서버가 다시 켜지면 배치도를 잃으므로 가끔 다시 보낸다
            if time.monotonic() - layout_at > self.LAYOUT_SEC:
                try:
                    self._request("POST", "/api/sim/layout/", self.layout_payload())
                    layout_at = time.monotonic()
                except urllib.error.HTTPError as e:
                    self._error(f"layout → {e.code}")
                    if e.code == 404:            # 웹에 지도 기능이 없으면 상태도 안 보낸다
                        return
                    self._stop.wait(2.0)
                    continue
                except (urllib.error.URLError, OSError) as e:
                    self._error(f"layout: {e}")
                    self._stop.wait(2.0)
                    continue
            with self._state_cv:
                while self._state_slot is None and not self._stop.is_set():
                    self._state_cv.wait(0.5)
                snap, self._state_slot = self._state_slot, None
            if snap is None:
                continue
            try:
                self._request("POST", "/api/sim/state/", snap)
                self.stats.states += 1
            except (urllib.error.URLError, OSError) as e:
                self._error(f"state: {e}")

    # ---------------- 시뮬레이션 쪽 (메인 루프에서 호출) ----------------
    def tick(self) -> None:
        self._publish_state()

    def next_unit(self, k: int) -> Unit | None:
        """셀 k가 다음에 만들 차량: 끊긴 작업 → 웹 배차 대기 1순위. 없으면 None (시뮬레이션 자체 차량)."""
        if self.cell and k != self.cell:
            return None
        with self._lock:
            rows = [(r, True) for r in self._resume] + [(r, False) for r in self._pending]
        for r, resumed in rows:
            if r["code"] in self.claimed or not r["part_no"].startswith(MODULE_PREFIX):
                continue
            self.claimed.add(r["code"])
            self.wo_of[r["code"]] = r["work_order"]
            self.stats.claimed += 1
            self.stats.resumed += resumed
            vehicle, car = r.get("vehicle_no") or r["work_order"], r.get("car_type") or r["part_no"][3:4]
            self.log(f"[bridge] t={self.o.now:.0f}s {r['code']}({r['work_order']} {vehicle} {r['part_no']}) → C{k}"
                     f"{' (이어받음)' if resumed else ''}")
            return Unit(vehicle, car, external_id=r["code"],
                        priority=1 if resumed or r.get("priority_boost", 0) > 0 else 0)
        return None

    def is_held(self, external_id: str) -> bool:
        """그 공급 작업의 작업지시가 AT_STATION 응답에서 HOLD(품번 불일치)됐는가."""
        return self.wo_of.get(external_id) in self.held

    def _on_event(self, e: dict) -> None:
        ext = e.get("external_id")
        if not ext or not str(ext).startswith("ST-"):
            return
        typ = e["type"]
        if typ in ("DISPATCHED", "AMR_ARRIVED", "HANDOVER_DONE"):
            payload = {"sim_t": e["t"], "sim_task": e.get("task")}
            if typ == "DISPATCHED":
                payload["expected_travel_sec"] = e.get("expected_travel_sec")
            body = {"event_type": typ, "amr_id": e.get("robot", ""), "source": self.source, "payload": payload}
            self._outbox.put((f"/api/supply-tasks/{ext[3:]}/events/", body, None))
        elif typ in ("CELL_START", "CELL_DONE"):
            wo = self.wo_of.get(ext)
            if wo is None:
                return
            ev = "AT_STATION" if typ == "CELL_START" else "FASTENED"
            body = {"event_type": ev, "source": self.source,
                    "payload": {"sim_t": e["t"], "cell": f"C{e['cell']}", "supply_task": ext}}
            self._outbox.put((f"/api/work-orders/{wo}/events/", body, wo))
