"""2차 KPI 실험: 목표 택트에서 라인을 안 세우는 최소 AMR 대수, 공급 방식별.

    python3 -m experiments.kpi2                 # 전부
    python3 -m experiments.kpi2 --only fleet --seeds 3

- 워밍업 15분 뒤 1시간을 잰다.
- 운반 시간 변동: MoRoOp 실측 작업 1,038건(실패 8건 포함)에서 하나를 뽑아 (작업 시간 − p10)을 적재 지연으로 더한다.
결과: docs/kpi2/results.json
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import random
import statistics as st
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from factory_twin.dispatcher import TaskState
from factory_twin.factory_sim import FactoryScenario, build_factory
from factory_twin.orchestrator import Config
from factory_twin.supply import TaktParams

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "kpi2"
MOROOP = ROOT.parent / "backend" / "ml" / "data" / "moroop_jobs.csv"
WARMUP = 900.0


def moroop_delays() -> list[float]:
    d = sorted(float(r["duration_sec"]) for r in csv.DictReader(MOROOP.open()))
    p10 = d[len(d) // 10]
    return [min(600.0, max(0.0, x - p10)) for x in d]      # 실패 건의 긴 꼬리는 10분에서 자른다


def run_one(spec: dict) -> dict:
    rng = random.Random(500 + spec["seed"])
    delays = moroop_delays() if spec.get("variability", True) else None
    cfg = Config(speed=1.0, load_delay=(lambda: rng.choice(delays)) if delays else None)
    sc = FactoryScenario(n_amr=spec["amr"], seed=spec["seed"], duration_sec=WARMUP + spec.get("hours", 1.0) * 3600,
                         mode="takt", cfg=cfg, takt=TaktParams(**spec["takt"]))
    orch, prod, log = build_factory(sc)
    frng = random.Random(1000 + spec["seed"])
    mtbf = spec.get("fault_every", 0)
    next_fault = WARMUP + frng.expovariate(1 / mtbf) if mtbf else float("inf")
    busy0 = done0 = None
    for _ in range(int(sc.duration_sec / sc.dt)):
        if busy0 is None and orch.now >= WARMUP:
            prod.reset_stats()
            busy0 = sum(a.busy_time for a in orch.agents.values())
            done0 = sum(t.state == TaskState.DONE for t in orch.tasks)
        if orch.now >= next_fault:
            orch.break_robot(frng.choice(list(orch.agents)), spec.get("fault_sec", 300))
            next_fault += frng.expovariate(1 / mtbf)
        prod.tick(sc.dt)
        orch.tick(sc.dt)
    T = orch.now - WARMUP
    cells = prod.cells
    target = len(cells) * T / prod.p.takt
    made = sum(c.produced for c in cells)
    stop = [(c.t_starved + c.t_blocked) / T * 60 for c in cells]          # 셀당 분/시간
    arr = sum(c.arrivals for c in cells)
    done = sum(t.state == TaskState.DONE for t in orch.tasks) - done0
    return {**{k: spec.get(k) for k in ("exp", "label", "x", "seed")}, "policy": prod.p.policy, "takt": prod.p.takt,
            "amr": spec["amr"],
            "attain_pct": round(100 * made / target, 1),
            "stop_min_per_h": round(st.mean(stop), 2),
            "stop_max_cell": round(max(stop), 2),
            "starved_min_per_h": round(st.mean(c.t_starved / T * 60 for c in cells), 2),
            "blocked_min_per_h": round(st.mean(c.t_blocked / T * 60 for c in cells), 2),
            "slots_max": max(c.max_slots for c in cells),
            "out_of_order_pct": round(100 * sum(c.out_of_order for c in cells) / arr, 1) if arr else 0.0,
            "moves_per_h": round(done / T * 3600, 1),
            "amr_util_pct": round(100 * (sum(a.busy_time for a in orch.agents.values()) - busy0) / (T * len(orch.agents)), 1),
            "backlog": sum(t.state == TaskState.PENDING for t in orch.tasks),
            "deadlocks": orch.deadlocks,
            "circulate_per_h": round(log.counts.get("CIRCULATE", 0) / orch.now * 3600, 1)}


TAKTS = (180, 240, 300)
FLEET = (4, 6, 8, 10, 12, 14, 16, 20)
NAMES = {"kanban": "라인 옆 재고(칸반)", "jis_seq": "JIS 순차(도착 후 다음)", "jis_buffer": "JIS 예측 호출 + 재정렬 버퍼",
         "kitting": "키팅(한 대분 묶음)"}


def experiments(seeds: int) -> list[dict]:
    S = range(seeds)
    specs = []
    # E1 공급 방식 × 택트 × AMR 대수
    for pol in NAMES:
        for tk in TAKTS:
            for n in FLEET:
                specs += [{"exp": "fleet", "label": f"{pol}|{tk}", "x": n, "amr": n,
                           "takt": {"policy": pol, "takt": tk}, "seed": s} for s in S]
    # 민감도는 모든 방식이 목표 근처인 운영점(택트 240초, AMR 16대)에서 본다
    op = {"takt": 240}
    # E2 호출 여유(safety) — 버퍼 크기와 라인 정지의 맞교환
    for pol in ("jis_buffer", "kitting"):
        for sf in (0, 120, 240, 480, 720):
            specs += [{"exp": "safety", "label": pol, "x": sf, "amr": 16,
                       "takt": {**op, "policy": pol, "safety_sec": sf}, "seed": s} for s in S]
    # E3 고장 민감도: 평균 고장 간격(초), 고장 한 번에 5분
    for pol in NAMES:
        for mtbf in (0, 3600, 1200, 600):
            specs += [{"exp": "mtbf", "label": pol, "x": mtbf, "amr": 16, "fault_every": mtbf,
                       "takt": {**op, "policy": pol}, "seed": s} for s in S]
    # E4 키팅 시간 민감도 (키팅이 목표를 겨우 맞추는 AMR 8대)
    for ks in (30, 60, 120, 180):
        specs += [{"exp": "kit_sec", "label": "kitting", "x": ks, "amr": 8,
                   "takt": {**op, "policy": "kitting", "kit_sec": ks}, "seed": s} for s in S]
    # E5 실측 변동 유무
    for pol in NAMES:
        for var in (False, True):
            specs += [{"exp": "variability", "label": pol, "x": int(var), "amr": 16, "variability": var,
                       "takt": {**op, "policy": pol}, "seed": s} for s in S]
    # E6 칸반 수량: 재고 공간과 라인 정지의 맞교환
    for q in (1, 2, 3):
        specs += [{"exp": "kanban_qty", "label": "kanban", "x": q, "amr": 16,
                   "takt": {**op, "policy": "kanban", "kanban_qty": q}, "seed": s} for s in S]
    return specs


METRICS = ["attain_pct", "stop_min_per_h", "stop_max_cell", "starved_min_per_h", "blocked_min_per_h", "slots_max",
           "out_of_order_pct", "moves_per_h", "amr_util_pct", "backlog", "deadlocks", "circulate_per_h"]


def summarize(rows: list[dict]) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r["exp"], r["label"], r["x"]), []).append(r)
    out = []
    for (exp, label, x), rs in groups.items():
        d = {"exp": exp, "label": label, "x": x, "n": len(rs), "policy": rs[0]["policy"], "takt": rs[0]["takt"]}
        for m in METRICS:
            v = [r[m] for r in rs]
            d[m] = round(st.mean(v), 2)
            d[m + "_sd"] = round(st.stdev(v), 2) if len(v) > 1 else 0.0
            d[m + "_worst"] = min(v) if m == "attain_pct" else max(v)
        out.append(d)
    return out


def min_fleet(summary: list[dict], stop_limit=1.0) -> dict:
    """공급 방식·택트별로 '셀당 평균 라인 정지 ≤ stop_limit 분/시간'(시드 평균)을 만족하는 최소 AMR.
    그보다 많은 대수에서도 계속 만족해야 한다 (우연히 한 번 통과한 건 치지 않는다)."""
    by: dict[str, list] = {}
    for d in summary:
        if d["exp"] == "fleet":
            by.setdefault(d["label"], []).append(d)
    best = {}
    for key, ds in by.items():
        ds.sort(key=lambda d: -d["x"])
        n = None
        for d in ds:
            if d["stop_min_per_h"] > stop_limit:
                break
            n = d["x"]
        best[key] = n
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--workers", type=int, default=22)
    args = ap.parse_args()
    specs = [s for s in experiments(args.seeds) if not args.only or s["exp"] in args.only]
    print(f"{len(specs)} runs")
    with ProcessPoolExecutor(args.workers) as ex:
        rows = list(ex.map(run_one, specs, chunksize=1))
    OUT.mkdir(parents=True, exist_ok=True)
    summary = summarize(rows)
    path = OUT / "results.json"
    old = json.loads(path.read_text()) if path.exists() and args.only else {"summary": [], "runs": []}
    keep = lambda xs: [r for r in xs if args.only and r["exp"] not in args.only]   # noqa: E731
    data = {"seeds": args.seeds, "summary": keep(old["summary"]) + summary, "runs": keep(old["runs"]) + rows}
    data["min_fleet"] = min_fleet(data["summary"])
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    for d in summary:
        print(f"{d['exp']:11} {d['label']:18} {str(d['x']):>5} 달성 {d['attain_pct']:6}% (최악 {d['attain_pct_worst']})  "
              f"정지 {d['stop_min_per_h']:5}분/h  버퍼 {d['slots_max']:4}  역순 {d['out_of_order_pct']:5}%  "
              f"가동 {d['amr_util_pct']}%  밀림 {d['backlog']}")
    print("min fleet:", data["min_fleet"])


if __name__ == "__main__":
    main()
