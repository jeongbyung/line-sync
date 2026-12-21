"""KPI 실험: 공장 5셀 · 가짜 AMR · 1시간 · 시드 여러 개.

    python3 -m experiments.kpi            # 전부 (24코어 기준 1~2분)
    python3 -m experiments.kpi --only fleet --seeds 3

결과: docs/kpi/results.json, 그래프는 experiments/plots.py
"""
from __future__ import annotations

import argparse
import json
import random
import statistics as st
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from factory_twin.factory_sim import FactoryScenario, build_factory, factory_kpis
from factory_twin.orchestrator import Config
from factory_twin.production import ParallelParams

OUT = Path(__file__).resolve().parent.parent / "docs" / "kpi"


def run_cell(spec: dict) -> dict:
    """단일 셀 레이아웃(양방향 통로 · 구간 · 버퍼)에서 교통 제어 비교."""
    from factory_twin.scenario import Scenario, run
    sc = Scenario(n_amr=spec["amr"], seed=spec["seed"], duration_sec=7200, tasks_per_hour=100,
                  layout_path=Path(__file__).resolve().parent.parent / "layouts" / "cell.json",
                  cfg=Config(**spec["cfg"]))
    k = run(sc)
    return {"exp": spec["exp"], "label": spec["label"], "x": spec.get("x"), "seed": spec["seed"],
            "finished_per_h": k["throughput_per_h"], "avg_lead_s": k["avg_lead_s"], "on_time_pct": k["on_time_pct"],
            "amr_util_pct": k["amr_util_pct"], "deadlocks": k["deadlocks"], "wait_sec_per_move": k["avg_wait_s"],
            "alarms": k["alarms"], "backlog": k["backlog"]}


def run_one(spec: dict) -> dict:
    if spec["exp"] == "traffic":
        return run_cell(spec)
    sc = FactoryScenario(n_amr=spec.get("amr", 20), seed=spec["seed"], duration_sec=spec.get("hours", 1.0) * 3600,
                         mode=spec.get("mode", "parallel"),
                         cfg=Config(speed=1.0, **spec.get("cfg", {})),
                         parallel=ParallelParams(**spec.get("par", {})))
    orch, prod, log = build_factory(sc)
    for s in orch.stations.values():
        s.pick_fail_prob = spec.get("pick_fail", 0.0)
    rng = random.Random(1000 + spec["seed"])
    mtbf = spec.get("fault_every", 0)           # 평균 고장 간격(초), 0이면 고장 없음
    next_fault = rng.expovariate(1 / mtbf) if mtbf else float("inf")
    for _ in range(int(sc.duration_sec / sc.dt)):
        if orch.now >= next_fault:
            orch.break_robot(rng.choice(list(orch.agents)), spec.get("fault_sec", 300))
            next_fault += rng.expovariate(1 / mtbf)
        prod.tick(sc.dt)
        orch.tick(sc.dt)
    k = factory_kpis(orch, prod, log, sc)
    if hasattr(prod, "jis_errors"):
        bad, total = prod.jis_errors()
        k["jis_bad_pct"] = round(100 * bad / total, 1) if total else 0.0
    k["starved_pct"] = round(st.mean(c["starved%"] for c in k["cells"].values()), 1)
    k["wait_sec_per_move"] = round(st.mean([t.wait_sec for t in orch.tasks if t.times.get("done")] or [0]), 1)
    k["alarms"] = log.counts.get("ALARM", 0)
    k["reroutes"] = log.counts.get("REROUTE_OBSTACLE", 0) + log.counts.get("DEADLOCK_RESOLVED", 0)
    return {"exp": spec["exp"], "label": spec["label"], "x": spec.get("x"), "seed": spec["seed"], **k}


def experiments(seeds: int) -> list[dict]:
    S = range(seeds)
    specs = []
    # E1 생산 방식 · JIS 요청 시점
    e1 = [("직렬 라인", {"mode": "serial"}),
          ("병렬 · JIS 없음", {"par": {"jis": False}}),
          ("병렬 · JIS(실림 기준)", {"par": {"jis_gate": "loaded"}}),
          ("병렬 · JIS(도착 기준)", {"par": {"jis_gate": "delivered"}}),
          ("병렬 · JIS(ETA 기준)", {"par": {"jis_gate": "eta"}})]
    specs += [{"exp": "mode", "label": l, **kw, "seed": s} for l, kw in e1 for s in S]
    # E2 AMR 대수
    for gate in ("delivered", "eta"):
        for n in (4, 6, 8, 10, 12, 16, 20):
            specs += [{"exp": "fleet", "label": f"JIS {gate}", "x": n, "amr": n, "par": {"jis_gate": gate}, "seed": s}
                      for s in S]
    # E3 배차 규칙 (작업 고르기 × 로봇 고르기)
    for tr in ("edd", "fifo"):
        for rr in ("nearest", "first"):
            specs += [{"exp": "dispatch", "label": f"{tr.upper()} × {rr}", "cfg": {"task_rule": tr, "robot_rule": rr},
                       "par": {"jis_gate": "eta"}, "seed": s} for s in S]
    # E4 교통 제어 (단일 셀 레이아웃, 시간당 100건, 2시간): 구간 예약 · 스테이션 접근 제어
    for z in (True, False):
        for b in (True, False):
            for n in (2, 3):
                specs += [{"exp": "traffic", "label": f"구간 {'on' if z else 'off'} · 접근 제어 {'on' if b else 'off'}",
                           "x": n, "amr": n, "cfg": {"use_zones": z, "station_buffer": b}, "seed": s} for s in S]
    # E5 외란: 이송 실패 · AMR 고장
    for pf, fe, lab in ((0, 0, "외란 없음"), (0.05, 0, "이송 실패 5%"), (0.15, 0, "이송 실패 15%"),
                        (0, 600, "고장 10분마다 5분"), (0.05, 600, "실패 5% + 고장")):
        specs += [{"exp": "disturb", "label": lab, "pick_fail": pf, "fault_every": fe, "par": {"jis_gate": "eta"},
                   "seed": s} for s in S]
    return specs


METRICS = ["finished_per_h", "moves_per_h", "amr_util_pct", "avg_lead_s", "on_time_pct", "starved_pct",
           "jis_bad_pct", "deadlocks", "wait_sec_per_move", "alarms", "reroutes", "backlog"]


def summarize(rows: list[dict]) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r["exp"], r["label"], r["x"]), []).append(r)
    out = []
    for (exp, label, x), rs in groups.items():
        d = {"exp": exp, "label": label, "x": x, "n": len(rs)}
        for m in METRICS:
            v = [r[m] for r in rs if r.get(m) is not None]
            if v:
                d[m] = round(st.mean(v), 1)
                d[m + "_sd"] = round(st.stdev(v), 1) if len(v) > 1 else 0.0
        out.append(d)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--workers", type=int, default=20)
    args = ap.parse_args()
    specs = [s for s in experiments(args.seeds) if not args.only or s["exp"] in args.only]
    with ProcessPoolExecutor(args.workers) as ex:
        rows = list(ex.map(run_one, specs, chunksize=1))
    OUT.mkdir(parents=True, exist_ok=True)
    summary = summarize(rows)
    (OUT / "results.json").write_text(json.dumps({"seeds": args.seeds, "summary": summary, "runs": rows},
                                                 ensure_ascii=False, indent=1))
    for d in summary:
        print(f"{d['exp']:8} {d['label']:28} {str(d['x'] or ''):>3} 완성품/h {d['finished_per_h']:5}  "
              f"가동률 {d['amr_util_pct']:4}%  리드 {d.get('avg_lead_s')}s  정시 {d.get('on_time_pct')}%  "
              f"JIS오류 {d.get('jis_bad_pct')}%  부품대기 {d.get('starved_pct')}%  교착 {d['deadlocks']}")


if __name__ == "__main__":
    main()
