"""3라인 지그 AGV 공장: 충돌·순서·불량 분기·완성품 적재가 규칙대로 도는지."""
import math

import pytest

from factory_twin.line3 import NG_CAP, PALLET_CAP, ST, Factory, Params
from factory_twin.production import Unit

SIZE = {"agv": (1.76, 0.92), "amr": (1.40, 1.24), "fork": (2.6, 1.2)}


def corners(v):
    L, W = SIZE[v.kind]
    c, s = math.cos(v.yaw), math.sin(v.yaw)
    return [(v.x + c * a - s * b, v.y + s * a + c * b)
            for a, b in ((L / 2, W / 2), (-L / 2, W / 2), (-L / 2, -W / 2), (L / 2, -W / 2))]


def overlap(a, b):
    """회전한 사각형 둘이 겹치는지 (분리축)."""
    if math.dist((a.x, a.y), (b.x, b.y)) > 2.6:
        return False
    pa, pb = corners(a), corners(b)
    for yaw in (a.yaw, a.yaw + math.pi / 2, b.yaw, b.yaw + math.pi / 2):
        ax = (math.cos(yaw), math.sin(yaw))
        qa, qb = [p[0] * ax[0] + p[1] * ax[1] for p in pa], [p[0] * ax[0] + p[1] * ax[1] for p in pb]
        if max(qa) < min(qb) or max(qb) < min(qa):
            return False
    return True


@pytest.fixture(scope="module")
def hour():
    f = Factory()
    f.ev, f.crash = [], []
    f.bus.subscribe(f.ev.append)
    i = 0
    while f.now < 3600:
        f.tick(0.1)
        i += 1
        if i % 3 == 0:
            for ln in f.lines:
                vs = ln.agvs + ln.amrs + [ln.fork]
                f.crash += [(round(f.now, 1), a.id, b.id) for n, a in enumerate(vs) for b in vs[n + 1:] if overlap(a, b)]
    return f


def test_no_vehicle_overlap(hour):
    assert hour.crash == []


def test_every_line_keeps_producing(hour):
    for ln in hour.lines:
        t = [e["t"] for e in hour.ev if e["type"] == "UNIT_FINISHED" and e["line"] == ln.k]
        assert ln.finished == len(t) > 60
        assert max(b - a for a, b in zip([0] + t, t + [3600])) < 200         # 오래 멈추지 않는다


def test_ng_goes_to_ng_rack_only(hour):
    bad = {e["vehicle"] for e in hour.ev if e["type"] == "INSPECT_NG"}
    good = {e["vehicle"] for e in hour.ev if e["type"] == "UNIT_FINISHED"}
    assert bad and bad <= set(hour.fault) and not bad & good
    stacked = {e["vehicle"] for e in hour.ev if e["type"] == "NG_STACKED"}
    assert stacked == bad or len(bad - stacked) <= len(hour.lines)          # 마지막에 포켓에 있던 것
    assert all(len(ln.ng) <= NG_CAP for ln in hour.lines)


def test_pallet_leaves_only_when_full(hour):
    for ln in hour.lines:
        assert all(len(d) in (0, PALLET_CAP) for d in ln.stored)
        assert ln.shipped % PALLET_CAP == 0
    assert any(e["type"] == "PALLET_STORED" for e in hour.ev)


def run(f, sec):
    end = f.now + sec
    while f.now < end:
        f.tick(0.1)


def web_factory(check, verdict, n=3):
    """웹 주문 n대를 가진 공장. check·verdict는 웹의 답."""
    f = Factory(1, Params(ng_every=0))
    orders = [Unit(f"V{i:03d}", "AB"[i % 2], external_id=f"ST-{i}") for i in range(1, n + 1)]
    f.unit_source = lambda line: orders.pop(0) if orders else None
    f.web_part_check, f.web_verdict = check, verdict
    f.ev = []
    f.bus.subscribe(f.ev.append)
    return f


def types(f, vehicle):
    return [e["type"] for e in f.ev if e.get("vehicle") == vehicle or e.get("task") == vehicle]


def test_web_order_event_order_and_pass():
    f = web_factory(lambda u: "ok", lambda u: "ok")
    run(f, 1500)
    seq = types(f, "V001")
    assert seq == ["DISPATCHED", "AMR_ARRIVED", "HANDOVER_DONE", "CELL_START", "CELL_DONE", "INSPECT_OK", "UNIT_FINISHED"]


def test_camera_follows_line_with_web_orders():
    f = Factory(3, Params(ng_every=0))
    assert f.web_line(2) == 2                                 # 웹 주문이 없으면 그대로
    orders = [Unit(f"V{i}", "A", external_id=f"ST-{i}") for i in range(3)]
    f.unit_source = lambda line: orders.pop(0) if orders and line == 3 else None
    run(f, 60)
    assert f.web_line(2) == 3


def test_web_verdict_ng_is_diverted():
    f = web_factory(lambda u: "ok", lambda u: "ng" if u.vehicle == "V002" else "ok")
    run(f, 1500)
    assert types(f, "V002")[-2:] == ["INSPECT_NG", "NG_STACKED"]
    assert types(f, "V003")[-1] == "UNIT_FINISHED"


def test_part_mismatch_is_not_fastened():
    f = web_factory(lambda u: "hold" if u.vehicle == "V001" else "ok", lambda u: "ok")
    run(f, 1500)
    seq = types(f, "V001")
    assert "CELL_DONE" not in seq and seq[-1] == "NG_STACKED"
    door = next(d for d in f.lines[0].ng if d["unit"].vehicle == "V001")
    assert door["reason"] == "품번 불일치" and door["parts"] == {"panel"}
    assert types(f, "V002")[-1] == "UNIT_FINISHED"            # 뒤 차량은 제 순서의 모듈을 받는다


def test_silent_web_does_not_stop_the_line():
    """웹이 답하지 않으면 그 차량은 합격이 아니라 불량 적치대로 가고, 라인은 계속 돈다."""
    f = web_factory(lambda u: None, lambda u: None)
    run(f, 1800)
    for v in ("V001", "V002", "V003"):
        assert types(f, v)[-3:] == ["VERDICT_TIMEOUT", "INSPECT_NG", "NG_STACKED"]
    assert [d["reason"] for d in f.lines[0].ng] == ["판정 없음 (웹 응답 없음)"] * 3
    assert f.finished > 20 and len(ST) == 6


def test_ng_ratio_follows_setting():
    for n in (1, 2, 4, 9):
        f = Factory(1, Params(ng_every=n))
        base = len(f.fault)
        inj = f._inj
        for _ in range(36):
            f.own_unit()
        assert len(f.fault) - base in (36 // n - 1, 36 // n, 36 // n + 1), (n, inj)


def test_idle_amrs_do_not_block_the_loop():
    """쉬는 AMR이 줄지어 있어도 뒤에서 일하러 가는 AMR에게 길을 비켜 준다 (4대면 라인이 멈추던 문제)."""
    f = Factory(1, Params(n_amr=4, ng_every=0))
    run(f, 1800)
    assert f.finished > 55


def test_runs_with_variation_and_breakdowns():
    f = Factory(1, Params(op_spread=0.1, load_delay=lambda r: r.uniform(0, 60), amr_mtbf=1800.0, n_agv=10, n_amr=3))
    down = []
    f.bus.subscribe(lambda e: down.append(e) if e["type"] == "AMR_DOWN" else None)
    vs = f.lines[0].agvs + f.lines[0].amrs
    for i in range(36000):
        f.tick(0.1)
        if i % 10 == 0:
            assert not any(overlap(a, b) for n, a in enumerate(vs) for b in vs[n + 1:]), f.now
    assert down and f.finished > 40


# ---------------------------------------------------------------- 웹 브리지 (HTTP는 가짜)
class FakeWeb:
    """V1 정상, V2 체결 재검토, V3 품번 불일치."""

    def __init__(self):
        self.posts, self.sim = [], {}
        self.rows = [{"id": i, "code": f"ST-{i}", "vehicle_no": f"V{i}", "car_type": "A", "work_order": f"WO-{i}",
                      "part_no": "DM-A01", "priority_boost": 0, "slack_sec": i} for i in (1, 2, 3)]

    def __call__(self, method, path, body=None):
        if path.startswith("/api/sim/"):
            self.sim[path.split("/")[3]] = body
            return 201, {}
        if method == "GET" and path == "/api/work-orders/":
            return 200, []
        if method == "GET" and "/work-orders/" in path:
            return 200, {"fastening": {"judgement": "REVIEW" if "WO-2" in path else "OK", "judgement_label": ""}}
        if method == "GET":
            return 200, self.rows if "PENDING" in path else []
        self.posts.append((path.split("/")[3], body["event_type"]))
        hold = body["event_type"] == "AT_STATION" and "WO-3" in path
        return 201, {"payload": {"hold_reason": "품번 불일치"} if hold else {}}


def test_line_bridge_routes_by_web_verdict(monkeypatch):
    import time

    from factory_twin.line_bridge import LineBridge
    web = FakeWeb()
    monkeypatch.setattr(LineBridge, "_request", lambda self, m, p, b=None: web(m, p, b))
    f = Factory(1, Params(ng_every=0))
    f.ev = []
    f.bus.subscribe(f.ev.append)
    br = LineBridge(f, "http://fake", "x", poll_sec=0.01, log=lambda *_: None)
    time.sleep(0.1)
    waited = set()
    while f.now < 1200:
        br.tick()
        if f.now < 200 and round(f.now * 10) % 50 == 0:
            waited |= {u["vehicle"] for u in br.state_payload()["lines"][0]["waiting"]}
        f.tick(0.1)
        if f.now % 4 < 0.1:
            time.sleep(0.004)
    br.close()
    assert types(f, "V1")[-1] == "UNIT_FINISHED"
    assert types(f, "V2")[-1] == "NG_STACKED" and types(f, "V3")[-1] == "NG_STACKED"
    reason = {d["unit"].vehicle: d["reason"] for d in f.lines[0].ng}
    assert reason == {"V2": "체결 재검토 (웹 판정)", "V3": "품번 불일치"}
    assert [e for w, e in web.posts if w in ("1", "WO-1")] == ["DISPATCHED", "AMR_ARRIVED", "HANDOVER_DONE", "AT_STATION", "FASTENED"]
    assert ("WO-3", "FASTENED") not in web.posts
    assert waited == {"V1", "V2", "V3"}                       # 투입 전에는 '대기'로 보인다
    assert web.sim["layout"]["kind"] == "line3" and len(web.sim["layout"]["nodes"]) == 6
    st = web.sim["state"]
    assert len(st["robots"]) == 13 and {r["type"] for r in st["robots"]} == {"agv", "amr", "fork"}


def test_unfinished_web_orders_are_resumed(monkeypatch):
    """모듈을 내려놓은 뒤 꺼진 주문은 다시 조립하고, 이미 보고한 운반은 다시 보고하지 않는다."""
    import time

    from factory_twin.line_bridge import LineBridge
    row = {"id": 5, "code": "ST-5", "vehicle_no": "V5", "car_type": "A", "work_order": "WO-5", "part_no": "DM-A01",
           "priority_boost": 0, "slack_sec": 0}
    done = {**row, "id": 6, "code": "ST-6", "vehicle_no": "V6", "work_order": "WO-6"}
    mock = {**row, "id": 7, "code": "ST-7", "vehicle_no": "V7", "work_order": "WO-7"}
    posts = []

    def web(self, method, path, body=None):
        if path.startswith("/api/sim/"):
            return 201, {}
        if path == "/api/work-orders/":
            return 200, [{"code": "WO-5", "status": "REQUESTED"}, {"code": "WO-6", "status": "FASTENED"},
                         {"code": "WO-7", "status": "HANDED_OVER"}]
        if method == "GET" and path.endswith("/events/"):
            return 200, [{"event_type": "DISPATCHED", "source": "mock" if "/7/" in path else "isaac", "occurred_at": "1"}]
        if method == "GET" and "/work-orders/" in path:
            return 200, {"fastening": {"judgement": "OK"}}
        if method == "GET":
            return 200, [row, done, mock] if "HANDED_OVER" in path else []
        posts.append((path.split("/")[3], body["event_type"]))
        return 201, {"payload": {}}

    monkeypatch.setattr(LineBridge, "_request", web)
    f = Factory(1, Params(ng_every=0))
    f.ev = []
    f.bus.subscribe(f.ev.append)
    br = LineBridge(f, "http://fake", "x", poll_sec=0.01, log=lambda *_: None)
    assert br.resume_ready.wait(2)
    while f.now < 400:
        f.tick(0.1)
        if f.now % 4 < 0.1:
            time.sleep(0.004)
    br.close()
    assert types(f, "V5")[-1] == "UNIT_FINISHED" and not types(f, "V6") and not types(f, "V7")
    assert posts == [("WO-5", "AT_STATION"), ("WO-5", "FASTENED")]


def test_first_web_order_is_judged_early():
    """시작할 때 대기 중이던 웹 주문은 시뮬 3분 안에 검사 결과까지 나온다 (시연 대기 시간)."""
    f = web_factory(lambda u: "ok", lambda u: "ok", n=1)
    while f.now < 400 and "INSPECT_OK" not in types(f, "V001"):
        f.tick(0.1)
    assert f.now < 180


def test_late_mismatch_is_still_caught(monkeypatch):
    """품번 확인 답이 조립 뒤에 와도 완성품으로 나가지 않는다."""
    from factory_twin.line_bridge import LineBridge
    monkeypatch.setattr(LineBridge, "_request", lambda self, m, p, b=None: (200, []))
    f = Factory(1, Params(ng_every=0))
    br = LineBridge(f, "http://fake", "x", poll_sec=0.01, log=lambda *_: None)
    u = Unit("V9", "A", external_id="ST-9")
    br.wo_of["ST-9"] = "WO-9"
    assert br._verdict(u) is None
    monkeypatch.setattr("factory_twin.line_bridge.WAIT_SEC", -1.0)
    assert br._verdict(u) == "none" and br._part_check(u) == "ok"      # 웹이 끝내 답하지 않으면 라인을 세우지 않는다
    br.held.add("WO-9")
    assert br._verdict(u) == "ng" and f.ng_reason(u) == "품번 불일치"
    br.close()


# ---------------------------------------------------------------- 로봇팔: 모든 작업 위치에 닿는지
def test_arms_reach_every_job():
    from factory_twin.isaac.line_arms import ARMS, FASTEN, Arm, plan
    from factory_twin.line3 import RACK_CAP, Op
    part = {"ST00": "panel", "ST10": "module", "ST20": "speaker", "ST40": "trim"}
    for st, role in ARMS:
        if role == "driver":
            ops = [Op("screw", 0, 1, data={"i": i, "n": len(FASTEN[st])}) for i in range(len(FASTEN[st]))]
        elif st in part:
            ops = [Op("pick", 0, 1, data={"part": part[st], "rack": r, "taken": t}) for r in (0, 1) for t in range(RACK_CAP[part[st]])]
            ops += [Op("connector", 0, 1)] if st == "ST20" else []
        elif st == "ST50":
            ops = [Op("unload", 0, 1, data={"pallet": i}) for i in (0, 1)]
        else:
            ops = [Op("ng_unload", 0, 1)]
        arm = Arm(st, role)
        for op in ops * 2:
            assert plan(arm, op), (st, role, op)
            step = max(abs(b[1][:5] - a[1][:5]).max() for a, b in zip(arm.keys, arm.keys[1:]))
            assert step < 2.9, (st, role, op.name, step)          # 키 하나 사이에 반 바퀴 넘게 돌지 않는다
            arm.at(1.0)


@pytest.mark.parametrize("st, part", [("ST10", "module"), ("ST20", "speaker"), ("ST40", "trim")])
def test_two_arms_never_touch(st, part):
    """팔이 두 대인 공정: 한 팔이 일하는 내내 쉬는 팔과 10 cm 넘게 떨어져 있다. 손에 든 부품도 센다."""
    from factory_twin.isaac.clearance import capsules, gap
    from factory_twin.isaac.line_arms import FASTEN, Arm, plan
    from factory_twin.line3 import RACK_CAP, Op
    H, D = Arm(st, "handler"), Arm(st, "driver")
    picks = [Op("pick", 0, 1, data={"part": part, "rack": r, "taken": t}) for r in (0, 1) for t in range(RACK_CAP[part])]
    jobs = {H: picks + ([Op("connector", 0, 1)] if st == "ST20" else []),
            D: [Op("screw", 0, 1, data={"i": i, "n": len(FASTEN[st])}) for i in range(len(FASTEN[st]))]}
    for arm, other in ((H, D), (D, H)):
        still = capsules(other)
        for op in jobs[arm]:
            assert plan(arm, op)
            for i in range(41):
                k = i / 40
                arm.at(k)
                g = gap(capsules(arm, part if op.name == "pick" and 0.28 <= k <= 0.84 else None), still)
                assert g > 0.10, (st, op.name, op.data, k, round(g, 3))


def test_door_leans_back_and_tools_follow():
    """도어는 로봇 반대쪽으로 15도 눕고, 나사 공구는 그 면에 수직으로 들어간다."""
    import numpy as np

    from factory_twin.isaac.line_arms import FASTEN, TILT, TIP, Arm, door_on, plan
    from factory_twin.line3 import ST_X, Op
    D = door_on(ST_X["ST10"], 0.0)
    assert D[1, 2] == pytest.approx(-math.sin(TILT)) and D[2, 1] == pytest.approx(math.sin(TILT)) and math.degrees(TILT) == pytest.approx(15)
    arm = Arm("ST10", "driver")
    for i, p in enumerate(FASTEN["ST10"]):
        assert plan(arm, Op("screw", 0, 1, data={"i": i, "n": 4}))
        arm.at(0.8)
        F = arm.links()[-1]
        assert np.allclose(F[:3, 2], -D[:3, 1], atol=1e-6)                                   # 면에 수직
        assert np.allclose(F[:3, 3] + F[:3, 2] * TIP["nutrunner"], (D @ [*p, 1])[:3], atol=1e-6)      # 공구 끝이 나사 위
        arm.at(1.0)


def test_swap_beats_waiting_at_the_market():
    """랙 채우기에 실측만큼 시간이 걸려도, 교환하면 AMR이 기다리지 않아 라인이 부품을 덜 기다린다."""
    out = {}
    for swap in (False, True):
        f = Factory(1, Params(ng_every=0, swap=swap, load_delay=lambda r: r.uniform(0, 60)))
        run(f, 2400)
        out[swap] = f.finished
        for bay in f.lines[0].bays.values():                  # 부품마다 랙은 공정 자리 둘 + 여분 하나를 넘지 않는다
            slots = sum(rk.present for rk in f.lines[0].racks.values() if rk.kind == bay.kind)
            moving = sum(a.rack is not None and a.rack.kind == bay.kind for a in f.lines[0].amrs)
            assert slots + moving + (bay.back is not None) + (bay.out is not None) == 3
    assert out[True] > out[False]


# ---------------------------------------------------------------- 공급 AMR 고장과 관제 조치
def fault_factory(**kw):
    f = Factory(1, Params(ng_every=0, **kw))
    f.ev = []
    f.bus.subscribe(f.ev.append)
    run(f, 120)
    return f, f.lines[0]


def test_path_fault_is_cleared_by_remote_retry():
    f, ln = fault_factory()
    ft = f.fault_now(1, "path")
    _, a = f.amr(ft.robot)
    at = (a.x, a.y)
    run(f, 20)
    assert (a.x, a.y) == at and ft.state == "down" and ft.level == "CRITICAL"         # 조치 전에는 그대로 서 있다
    assert ln.act(a, "retry") == "" and ln.act(a, "retry")                            # 진행 중에는 다시 못 누른다
    run(f, 6)
    assert a.fault is None and ft.resolution == "원격 재시도" and 24 < ft.stop_sec < 27 and 19 < ft.first_action < 21
    run(f, 60)
    assert (a.x, a.y) != at


def test_drive_fault_needs_a_person_and_frees_the_lane():
    f, ln = fault_factory()
    ft = f.fault_now(1, "drive")
    _, a = f.amr(ft.robot)
    ln.act(a, "retry")
    run(f, 6)
    assert ft.state == "down" and ft.tries == 1                                       # 재시도로는 안 풀린다
    assert ln.act(a, "dispatch") == ""
    states, sp, w = [], ln.spare, ln.worker
    assert sp.phase == "SPARE" and sp.off and not any(rk.claimed == sp.id for rk in ln.racks.values())
    while a.fault is not None and f.now < 1500:
        f.tick(0.1)
        states.append(ft.state)
        if ft.state == "manual" and states[-2] == "called":
            assert math.dist((w.x, w.y), (a.x, a.y)) < 3                              # 작업자가 와 있어야 움직인다
        if ft.state == "swap":
            assert a.off and a.rack is None and ln.blocked_by(a) == 0                 # 들고 있던 랙은 내려놓고 통로를 비웠다
    assert [s for i, s in enumerate(states) if i == 0 or states[i - 1] != s] == ["called", "manual", "swap", "done"]
    assert "예비 AMR 투입" in ft.resolution and ft.stop_sec < 60
    run(f, 600)
    assert a.off and a.phase == "OUT" and not sp.off and not w.out                    # 고장 난 차는 안 돌아오고 예비차가 일한다
    assert sum(not x.off for x in ln.amrs) == f.p.n_amr
    assert sp.job is not None or any(e.get("robot") == sp.id for e in f.ev)
    assert f.fault_now(1, "drive") is None and f.fault_now(1, "path") is not None     # 구동부 고장은 라인마다 한 번만


def test_drive_fault_without_spare_runs_with_fewer_amrs():
    f, ln = fault_factory(spare=False)
    ft = f.fault_now(1, "drive")
    _, a = f.amr(ft.robot)
    ln.act(a, "dispatch")
    run(f, 900)
    assert ft.state == "done" and a.off and "AS 대기" in ft.resolution
    n = ln.finished
    run(f, 600)
    assert ln.finished > n + 8


def test_unattended_drive_fault_still_needs_a_person():
    f, _ = fault_factory(amr_mttr=300.0)
    ft = f.fault_now(1, "drive")
    run(f, 310)
    assert ft.state == "called" and ft.first_action is None                           # 저절로 낫지 않는다


def test_worker_can_fix_a_path_fault_on_the_spot():
    f, ln = fault_factory()
    ft = f.fault_now(1, "path")
    _, a = f.amr(ft.robot)
    ln.act(a, "dispatch")
    run(f, 62)
    assert ft.state == "done" and ft.resolution == "현장에서 바로잡음" and not a.off and ln.spare.off
    run(f, 60)
    assert not ln.worker.out and ln.worker.mode == "idle"


@pytest.mark.parametrize("t", [100, 117, 133, 150, 190, 231, 260, 305])
def test_amrs_slow_down_and_never_hit_the_worker(t):
    f, ln = Factory(1, Params()), None
    ln, w = f.lines[0], f.lines[0].worker
    run(f, t)
    ft = f.fault_now(1, "drive")
    _, a = f.amr(ft.robot)
    ln.act(a, "dispatch")
    near, slow = 0, {}
    while f.now < t + 420:
        was = {b.id: (b.x, b.y) for b in ln.amrs}
        f.tick(0.1)
        for b in ln.amrs:
            if b is a or b.off or not w.out:
                continue
            v, d = math.dist(was[b.id], (b.x, b.y)) / 0.1, math.dist((b.x, b.y), (w.x, w.y))
            near += d < 5
            assert not (v > 0.02 and d < 1.0), (f.now, b.id, v, d)
            slow[b.id] = slow.get(b.id, 0) + 1 if d < 5.5 else 0
            assert not (v > 0.35 and slow[b.id] > 20), (f.now, b.id, v, d)            # 2초 안에 서행으로 줄인다
    assert near and ft.state == "done"


@pytest.mark.parametrize("code", ["drive", "path"])
@pytest.mark.parametrize("t", list(range(100, 420, 23)))
def test_worker_never_walks_through_an_amr(t, code):
    f = Factory(1, Params())
    ln, w = f.lines[0], f.lines[0].worker
    run(f, t)
    ft = f.fault_now(1, code)
    _, a = f.amr(ft.robot)
    ln.act(a, "dispatch")
    met = 0
    while f.now < t + 420:
        f.tick(0.1)
        for b in ln.amrs:
            dx, dy, c, s = w.x - b.x, w.y - b.y, math.cos(b.yaw), math.sin(b.yaw)
            half = 0.62 if b.rack else 0.42
            assert abs(dx * c + dy * s) > 0.70 + 0.2 or abs(dy * c - dx * s) > half + 0.2, (f.now, b.id, b.phase, w.mode, (w.x, w.y), (b.x, b.y))
        if ft.state == "manual" and not met:
            met = math.dist((w.x, w.y), (a.x, a.y))
    assert ft.state == "done" and not w.out and (code == "path" or met < 3)


def test_unattended_fault_is_found_late():
    f, _ = fault_factory(amr_mttr=300.0)
    ft = f.fault_now(1, "path")
    run(f, 299)
    assert ft.state == "down"
    run(f, 3)
    assert ft.state == "done" and ft.resolution == "현장에서 발견해 복구" and ft.first_action is None


@pytest.mark.parametrize("seed", range(6))
def test_many_faults_never_collide_or_stop_the_line(seed):
    """고장이 잦아도(평균 5분에 한 번) 차끼리 겹치지 않고, 조치하면 라인이 계속 돈다."""
    f = Factory(1, Params(op_spread=0.1, load_delay=lambda r: r.uniform(0, 60), amr_mtbf=300.0, hard_ratio=0.5, react=15.0), seed)
    ln, last, t = f.lines[0], 0, 0.0
    vs = ln.agvs + ln.amrs
    for i in range(54000):
        f.tick(0.1)
        if i % 5 == 0:
            assert not any(overlap(a, b) for n, a in enumerate(vs) for b in vs[n + 1:]), f.now
        if ln.finished != last:
            last, t = ln.finished, f.now
        assert f.now - t < 900, (f.now, [(a.id, a.phase, a.fault and a.fault.state) for a in ln.amrs])
    assert len(f.faults) > 20 and {x.code for x in f.faults} == {"path", "drive"}
    for kind, bay in ln.bays.items():
        assert sum(rk.present for rk in ln.racks.values() if rk.kind == kind) + (bay.back is not None) + (bay.out is not None) \
            + sum(a.rack is not None and a.rack.kind == kind for a in ln.amrs) == 3


class FakeIncidentWeb:
    """고장 API만 흉내 내는 웹. 관제자는 고장이 보이면 재시도하고, 실패하면 현장 출동을 누른다."""

    def __init__(self):
        self.inc, self.acts, self.demo, self.down = {}, [], [], 0
        self.inc[1] = {"id": 1, "sim_key": "isaac-0-9", "source": "isaac", "status": "OPEN"}        # 지난 실행이 남긴 것

    def __call__(self, method, path, body=None):
        import urllib.error
        if "/incidents/" in path and method == "POST" and self.down:
            self.down -= 1
            raise urllib.error.URLError("웹이 잠깐 꺼짐")
        if method == "POST" and path == "/api/incidents/":
            r = {"id": len(self.inc) + 1, "status": "OPEN", **body}
            self.inc[r["id"]] = r
            self._press(r["id"], "retry")
            return 201, r
        if method == "PATCH" and path.startswith("/api/incidents/"):
            self.inc[int(path.split("/")[3])].update(body)
            return 200, {}
        if method == "PATCH" and path.startswith("/api/incident-actions/"):
            a = self.acts[int(path.split("/")[3])]
            a.update(body)
            if a["status"] == "FAILED" and a["kind"] == "retry":
                self._press(a["incident"], "dispatch")
            return 200, {}
        if path.startswith("/api/incidents/"):
            return 200, [r for r in self.inc.values() if r["status"] in ("OPEN", "ACTING")]
        if path.startswith("/api/incident-actions/"):
            return 200, [a for a in self.acts if a["status"] == "PENDING"]
        if path == "/api/sim/faults/":
            return 200, list(self.demo)
        return 200, []

    def _press(self, inc, kind):
        self.acts.append({"id": len(self.acts), "incident": inc, "kind": kind, "status": "PENDING"})


@pytest.mark.parametrize("code, kinds, how", [("path", ["retry"], "원격 재시도"), ("drive", ["retry", "dispatch"], "예비 AMR 투입 (고장 차는 AS 대기)")])
def test_bridge_runs_operator_actions(monkeypatch, code, kinds, how):
    import time

    from factory_twin.line_bridge import LineBridge
    web = FakeIncidentWeb()
    monkeypatch.setattr(LineBridge, "_request", lambda self, m, p, b=None: web(m, p, b))
    f = Factory(1, Params(ng_every=0))
    br = LineBridge(f, "http://fake", "x", poll_sec=0.01, log=lambda *_: None)
    time.sleep(0.9)
    assert web.inc[1]["status"] == "CLOSED"                    # 지난 실행의 고장은 닫는다
    web.down = 1                                               # 첫 등록은 실패해도 다시 보낸다
    web.demo.append({"id": 7, "line": 1, "code": code})
    seen, end = [], time.time() + 12
    while time.time() < end and not (2 in web.inc and web.inc[2]["status"] == "RESOLVED"):
        br.tick()
        f.tick(0.1)
        seen += [r["fault"] for r in br.state_payload()["robots"] if r["broken"]]
        time.sleep(0.0005)
    br.close()
    r = web.inc[2]
    assert (r["status"], r["resolution"], r["code"]) == ("RESOLVED", how, code) and r["stop_sec"] > 0 and r["response_sec"] > 0
    assert [(a["kind"], a["status"]) for a in web.acts] == list(zip(kinds, ["FAILED", "SUCCEEDED"][-len(kinds):]))
    assert seen and seen[-1]["id"] == 2 and {"blocked", "shortage", "sec"} <= seen[0].keys() and len(f.faults) == 1


@pytest.mark.parametrize("n_amr, ng, seed", [(2, 0, 4), (2, 0, 5), (2, 9, 0), (2, 9, 2), (3, 3, 3)])
def test_trim_racks_never_deadlock_the_supply_lane(n_amr, ng, seed):
    """채워 둔 트림 랙보다 많은 AMR이 가지러 가 통로를 막던 문제. AMR 2대인 네 조건은 고치기 전 코드에서 라인이 영영 멈췄다."""
    f = Factory(1, Params(n_amr=n_amr, ng_every=ng, op_spread=0.1, load_delay=lambda r: r.uniform(0, 80)), seed)
    ln, last, t = f.lines[0], 0, 0.0
    while f.now < 9000:
        f.tick(0.1)
        n = ln.finished + ln.ng_total
        if n != last:
            last, t = n, f.now
        assert f.now - t < 400, [(a.id, a.phase, a.job and a.job.kind) for a in ln.amrs]
