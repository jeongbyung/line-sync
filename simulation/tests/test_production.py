"""병렬 셀: 도어는 뗀 차로 돌아가고, 차종에 맞는 모듈이 달리고, 나사는 두 상자로 돌아간다."""
from factory_twin.factory_sim import FactoryScenario, build_factory, run_factory
from factory_twin.production import ParallelParams


def _run(minutes, warm=True, **par):
    sc = FactoryScenario(n_amr=20, seed=0, duration_sec=minutes * 60, parallel=ParallelParams(**par))
    orch, prod, _ = build_factory(sc)
    if warm:
        prod.warm_start()
    low = {c.k: c.screws for c in prod.cells}
    for _ in range(int(sc.duration_sec / sc.dt)):
        prod.tick(sc.dt)
        orch.tick(sc.dt)
        for c in prod.cells:
            low[c.k] = min(low[c.k], c.screws)
    return orch, prod, low


def test_door_returns_to_its_own_vehicle_with_matching_module():
    orch, prod, _ = _run(30)
    assert len(prod.mounted) > 20 and len(prod.mounted) == len(set(prod.mounted))
    by = {}
    for t in orch.tasks:
        if t.vehicle:
            by.setdefault(t.vehicle, {})[t.kind] = t
    checked = 0
    for v in prod.mounted:
        t = by[v]
        if "blank" in t:                                       # 웜 스타트로 깔아 둔 차량은 공급 작업이 없다
            assert t["blank"].dropoff == t["module"].dropoff      # 같은 셀로 도어와 모듈이 왔다
            assert t["blank"].car_type == t["module"].car_type == t["finished"].car_type
            assert t["module"].pickup in prod.module_docks(t["module"].car_type)
            checked += 1
    assert checked > 15
    assert {t.car_type for t in orch.tasks if t.kind == "module"} == {"A", "B"}      # 섞어 만든다


def test_screw_box_serves_many_doors_without_stopping_the_cell():
    orch, prod, low = _run(60)
    made = sum(c.produced for c in prod.cells)
    boxes = [t for t in orch.tasks if t.kind == "screws"]
    empties = [t for t in orch.tasks if t.kind == "return"]
    assert made > 40 and 0 < len(boxes) <= made / 20 + 5 and len(empties) == len(boxes)
    assert min(low.values()) > 0                                # 한 상자가 비어도 다른 상자로 버틴다
    assert all(0 < c.screws <= 40 for c in prod.cells)


def test_cold_start_fills_two_screw_boxes_per_cell():
    orch, prod, _ = _run(10, warm=False)
    assert len([t for t in orch.tasks if t.kind == "screws"]) == 10
    assert prod.jis_errors()[0] == 0


def test_serial_line_report_still_works():
    k = run_factory(FactoryScenario(n_amr=20, seed=0, duration_sec=300, mode="serial"))
    assert len(k["cells"]) == 5
