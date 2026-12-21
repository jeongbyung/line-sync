"""2차 실험 공급 모델: 순서 공급은 라인에 순서대로만 들어가고, 칸반은 순서와 무관하다."""
from factory_twin.factory_sim import FactoryScenario, build_factory
from factory_twin.orchestrator import Config
from factory_twin.supply import TaktParams


def _run(policy, amr=20, minutes=40, **kw):
    sc = FactoryScenario(n_amr=amr, seed=1, duration_sec=minutes * 60, mode="takt", cfg=Config(speed=1.0),
                         takt=TaktParams(policy=policy, takt=180, **kw))
    orch, prod, _ = build_factory(sc)
    consumed = {c.k: [] for c in prod.cells}
    orig = prod._consume

    def spy(c):
        consumed[c.k].append(c.started)
        orig(c)
    prod._consume = spy
    for _ in range(int(sc.duration_sec / sc.dt)):
        prod.tick(sc.dt)
        orch.tick(sc.dt)
    return orch, prod, consumed


def test_sequenced_policies_consume_units_in_order_and_produce():
    for pol in ("jis_seq", "jis_buffer", "kitting"):
        _, prod, consumed = _run(pol)
        for k, us in consumed.items():
            assert us == list(range(len(us))), (pol, k)
        assert sum(c.produced for c in prod.cells) > 25, pol


def test_kitting_halves_part_moves():
    _, kit, _ = _run("kitting")
    _, buf, _ = _run("jis_buffer")
    kit_moves = sum(c.arrivals for c in kit.cells) / max(1, sum(c.produced for c in kit.cells))
    buf_moves = sum(c.arrivals for c in buf.cells) / max(1, sum(c.produced for c in buf.cells))
    assert kit_moves < 0.7 * buf_moves


def test_kanban_slots_are_variants_times_qty():
    _, prod, _ = _run("kanban", minutes=10, kanban_qty=2)
    assert all(c.max_slots == 2 * 4 * 2 for c in prod.cells)
