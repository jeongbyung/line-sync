"""웹 브리지: HTTP를 가짜로 바꿔서 흐름만 확인한다."""
import time

from factory_twin.bridge import WebBridge, web_env
from factory_twin.factory_sim import FactoryScenario, build_factory


class FakeWeb:
    def __init__(self, rows, hold=(), orphans=()):
        """orphans: [(row, 마지막 DISPATCHED의 source)] — 이전 실행이 남긴 운반 중 작업"""
        self.rows, self.hold, self.posts = rows, set(hold), []
        self.orphans = list(orphans)
        self.sim = {}                       # /api/sim/<layout|state>/ 로 받은 마지막 내용

    def __call__(self, method, path, body=None):
        if path.startswith("/api/sim/"):
            self.sim[path.split("/")[3]] = body
            return 201, {}
        if method == "GET" and path.endswith("/events/"):
            src = next(s for r, s in self.orphans if f"/{r['id']}/" in path)
            return 200, [{"event_type": "SUPPLY_REQUESTED", "source": "web", "occurred_at": "1"},
                         {"event_type": "DISPATCHED", "source": src, "occurred_at": "2"}]
        if method == "GET" and "status=DISPATCHED" in path:
            return 200, [r for r, _ in self.orphans]
        if method == "GET" and "status=ARRIVED" in path:
            return 200, []
        if method == "GET":
            return 200, [r for r in self.rows if r["code"] not in self.dispatched()]
        self.posts.append((path, body["event_type"]))
        wo = path.split("/")[3]
        if body["event_type"] == "AT_STATION" and wo in self.hold:
            return 201, {"payload": {"hold_reason": "품번 불일치"}}
        return 201, {"payload": {}}

    def dispatched(self):
        return {f"ST-{p.split('/')[3]}" for p, e in self.posts if e == "DISPATCHED"}


def _row(i, wo, part="DM-A01"):
    return {"id": i, "code": f"ST-{i}", "vehicle_no": f"V{i:03d}", "car_type": part[3], "work_order": wo, "part_no": part, "pickup": "창고-B2",
            "priority_boost": 0, "slack_sec": i}


def _run(web, minutes=12, cell=1):
    sc = FactoryScenario(n_amr=20, seed=0)
    orch, prod, _ = build_factory(sc)
    prod.warm_start()
    WebBridge._request = lambda self, m, p, b=None: web(m, p, b)
    br = WebBridge(prod, "http://fake", "x", cell=cell, poll_sec=0.01, log=lambda *_: None)
    for _ in range(int(minutes * 60 / sc.dt)):
        br.tick()
        prod.tick(sc.dt)
        orch.tick(sc.dt)
        if orch.now % 5 < sc.dt:
            time.sleep(0.02)          # 조회 스레드가 돌 틈
    br.close()
    return prod, br


def test_web_cell_follows_web_order_and_reports_events():
    web = FakeWeb([_row(1, "WO-1"), _row(2, "WO-2"), _row(3, "WO-3", part="TR-A01")])
    prod, br = _run(web)
    assert br.stats.claimed == 2                       # 트림(TR)은 운반 대상이 아니다
    events = [e for p, e in web.posts if "/supply-tasks/1/" in p]
    assert events == ["DISPATCHED", "AMR_ARRIVED", "HANDOVER_DONE"]
    wo1 = [e for p, e in web.posts if "/work-orders/WO-1/" in p]
    assert wo1 == ["AT_STATION", "FASTENED"]
    # 도어는 뗀 차로 돌아간다. 웹 차량은 지정한 셀에서만 만들고, 다른 셀은 자체 차량(S…)을 만든다
    assert {"V001", "V002"} <= set(prod.mounted)
    assert {t.dropoff for t in prod.o.tasks if t.kind == "blank" and t.vehicle in ("V001", "V002")} == {"C1_IN"}


def test_hold_blocks_fastened_and_assembly():
    """HOLD(품번 불일치)된 대수는 웹에 FASTENED를 안 보낼 뿐 아니라, 시뮬레이션도 체결하지 않고 보류 구역으로 보낸다."""
    web = FakeWeb([_row(1, "WO-1"), _row(2, "WO-2")], hold={"WO-1"})
    prod, br = _run(web, minutes=15)
    wo1 = [e for p, e in web.posts if "/work-orders/WO-1/" in p]
    assert wo1 == ["AT_STATION"] and br.stats.held == 1
    c1 = prod.cells[0]
    assert c1.held == 1                                    # 셀 1에서 한 대가 체결 없이 나감
    assert [e for p, e in web.posts if "/work-orders/WO-2/" in p] == ["AT_STATION", "FASTENED"]   # 다음 대수는 정상
    holds = [t for t in prod.o.tasks if t.kind == "hold"]
    assert len(holds) == 1 and holds[0].pickup == c1.out_dock


def test_web_orders_spread_over_free_cells():
    """셀을 지정하지 않으면 웹 작업지시가 먼저 비는 셀로 나뉘고, 웹 순서대로 배정된다."""
    web = FakeWeb([_row(i, f"WO-{i}", part="DM-A01" if i % 2 else "DM-B01") for i in range(1, 6)])
    prod, br = _run(web, cell=None)
    blanks = [t for t in prod.o.tasks if t.kind == "blank" and t.vehicle.startswith("V")]
    assert [t.vehicle for t in blanks] == [f"V{i:03d}" for i in range(1, 6)]
    assert len({t.dropoff for t in blanks}) >= 4
    fastened = [p for p, e in web.posts if e == "FASTENED"]
    assert br.stats.claimed == 5 and len(fastened) == len(set(fastened)) == 5


def test_factory_keeps_running_without_web_orders():
    prod, br = _run(FakeWeb([]), minutes=8)
    assert br.stats.claimed == 0 and prod.cells[0].produced >= 2
    assert all(v.startswith("S") for v in prod.mounted)


def test_resumes_own_orphaned_tasks_first_and_leaves_others():
    """이전 실행이 운반 중에 꺼져 웹에 DISPATCHED로 남은 작업: 이 브리지(isaac)가 배차한 것만 먼저 다시 운반."""
    web = FakeWeb([_row(1, "WO-1")], orphans=[(_row(7, "WO-7"), "isaac"), (_row(8, "WO-8"), "mock")])
    _, br = _run(web)
    order = [p.split("/")[3] for p, e in web.posts if e == "DISPATCHED"]
    assert order[0] == "7" and "8" not in order and "1" in order
    assert br.stats.resumed == 1
    assert [e for p, e in web.posts if "/supply-tasks/7/" in p] == ["DISPATCHED", "AMR_ARRIVED", "HANDOVER_DONE"]


def test_publishes_layout_and_live_state_for_web_map():
    web = FakeWeb([_row(1, "WO-1")])
    _, br = _run(web, minutes=3)
    lay, st = web.sim["layout"], web.sim["state"]
    assert len(lay["nodes"]) > 100 and lay["links"] and len(lay["cells"]) == 5
    assert len(st["robots"]) == 20 and {"x", "y", "yaw", "phase", "task"} <= set(st["robots"][0])
    assert len(st["cells"]) == 5 and st["t"] > 0 and br.stats.states >= 1
    assert lay["labels"]["A"] == "도어 탈거장"
    assert {"units", "count", "boxes", "max_units", "coming"} <= set(st["cells"][0]["screws"])


def test_env_reads_old_and_new_names(tmp_path, monkeypatch):
    for k in ("CELLSYNC_URL", "CELLSYNC_TOKEN", "LINESYNC_URL", "LINESYNC_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    p = tmp_path / ".env"
    p.write_text("CELLSYNC_URL=http://old\nCELLSYNC_TOKEN=a\n")        # 이름을 바꾸기 전에 만든 .env
    assert web_env(p) == {"LINESYNC_URL": "http://old", "LINESYNC_TOKEN": "a"}
    p.write_text("CELLSYNC_TOKEN=a\nLINESYNC_TOKEN=b\n")
    assert web_env(p)["LINESYNC_TOKEN"] == "b"
    monkeypatch.setenv("CELLSYNC_TOKEN", "c")                            # 환경 변수가 파일보다 먼저
    assert web_env(p)["LINESYNC_TOKEN"] == "c"


def test_layout_is_sent_again_for_a_restarted_web(monkeypatch):
    web = FakeWeb([])
    monkeypatch.setattr(WebBridge, "LAYOUT_SEC", 0.0)
    sent = []
    real = web.__call__
    monkeypatch.setattr(WebBridge, "_request", lambda self, m, p, b=None: (sent.append(p), real(m, p, b))[1])
    orch, prod, _ = build_factory(FactoryScenario(n_amr=4, seed=0))
    br = WebBridge(prod, "http://fake", "x", poll_sec=0.01, state_sec=0.0, log=lambda *_: None)
    for _ in range(20):
        br.tick()
        time.sleep(0.01)
    br.close()
    assert sent.count("/api/sim/layout/") >= 2
