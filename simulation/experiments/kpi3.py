"""KPI 3차 실험: 3라인 지그 AGV 공장에서 차량이 몇 대 필요한가.

    python3 -m experiments.kpi3      # 약 1분 (코어 수만큼 나눠 돌림) → docs/kpi3/results.json, docs/images/kpi3_*.png

- 랙 교환을 넣기 전 방식(swap=False: AMR이 랙을 채우는 동안 기다림)으로 돌린다. 교환과 고장 관제는 kpi4.py.
- 라인끼리는 통로·설비·재고를 나누지 않으므로 라인 하나만 돌린다. 공장 전체는 3배다.
- 변동: 공정 작업 시간 표준편차 10%(가정), 랙 채우는 시간에 MoRoOp 실측 지연(성공 건)을 더함.
- 워밍업 15분 뒤 1시간을 재고, 시드 20개로 반복한다.
"""
from __future__ import annotations

import json
import os
import statistics as st
from multiprocessing import Pool
from pathlib import Path

from factory_twin import line3 as L

ROOT = Path(__file__).resolve().parent.parent
MOROOP = ROOT.parent / "backend" / "ml" / "data" / "moroop_jobs.csv"
OUT = ROOT / "docs" / "kpi3"
WARM, SPAN, SEEDS = 900.0, 3600.0, 20
CAP = dict(L.RACK_CAP)
DELAYS: list[float] = []


def delays() -> list[float]:
    """MoRoOp 키트 공급 작업의 (작업 시간 − 하위 10%). 실패 건은 AMR 고장 실험에서 따로 본다."""
    from .kpi2 import moroop_delays
    return [d for d in moroop_delays() if d < 250]


def one(job):
    exp, x, series, agv, amr, scale, ng, mtbf, vary, seed = job
    global DELAYS
    if vary and not DELAYS:
        DELAYS = delays()
    L.RACK_CAP.update({k: max(1, round(v * scale)) for k, v in CAP.items()})
    f = L.Factory(1, L.Params(n_agv=agv, n_amr=amr, swap=False, ng_every=ng, op_spread=0.10 if vary else 0.0, amr_mtbf=mtbf,
                              load_delay=(lambda r: r.choice(DELAYS)) if vary else None), seed)
    ln, dt, busy, n = f.lines[0], 0.1, 0, 0
    while f.now < WARM:
        f.tick(dt)
    done, wait = ln.finished, {s: ln.st[s].t_wait for s in L.ST}
    while f.now < WARM + SPAN:
        f.tick(dt)
        n += amr
        busy += sum(a.phase != "IDLE" for a in ln.amrs if not a.off)
    return {"exp": exp, "x": x, "series": series, "per_h": (ln.finished - done) / SPAN * 3600,
            "amr_busy": 100 * busy / n, "wait": {s: 100 * (ln.st[s].t_wait - wait[s]) / SPAN for s in L.ST}}


def jobs():
    base = dict(agv=8, amr=2, scale=1.0, ng=0, mtbf=0.0, vary=True)
    rows = []

    def add(exp, x, series="", **kw):
        c = {**base, **kw}
        rows.extend((exp, x, series, c["agv"], c["amr"], c["scale"], c["ng"], c["mtbf"], c["vary"], s) for s in range(SEEDS))
    for m in (1, 2, 3, 4):
        add("amr", m, "변동 있음", amr=m)
        add("amr", m, "변동 없음", amr=m, vary=False)
        add("amr", m, "30분마다 5분 고장", amr=m, mtbf=1800.0)
    for g in (6, 7, 8, 9, 10, 12):
        for m in (2, 3):
            add("agv", g, f"AMR {m}대", agv=g, amr=m)
    for c in (0.5, 0.75, 1.0, 1.25, 1.5):
        for m in (2, 3):
            add("rack", c, f"AMR {m}대", scale=c, amr=m)
    for q in (0, 20, 9, 5):
        add("ng", q, "", ng=q)
    return rows


def main():
    J = jobs()
    with Pool(max(1, (os.cpu_count() or 4) - 2)) as pool:
        R = pool.map(one, J, chunksize=2)
    groups: dict = {}
    for r in R:
        groups.setdefault((r["exp"], r["x"], r["series"]), []).append(r)
    out = []
    for (exp, x, series), rs in groups.items():
        v = [r["per_h"] for r in rs]
        out.append({"exp": exp, "x": x, "series": series, "n": len(v), "per_h": round(st.mean(v), 1), "sd": round(st.stdev(v), 1),
                    "min": round(min(v), 1), "max": round(max(v), 1), "amr_busy": round(st.mean(r["amr_busy"] for r in rs), 1),
                    "wait": {s: round(st.mean(r["wait"][s] for r in rs), 1) for s in L.ST}})
    OUT.mkdir(parents=True, exist_ok=True)
    d = delays()
    meta = {"warm_sec": WARM, "span_sec": SPAN, "seeds": SEEDS, "op_spread": 0.10, "delay_n": len(d),
            "delay_mean": round(st.mean(d), 1), "delay_p50": round(st.median(d), 1), "delay_max": round(max(d), 1)}
    (OUT / "results.json").write_text(json.dumps({"meta": meta, "summary": out}, ensure_ascii=False, indent=1))
    print(meta)
    for r in out:
        print(f"{r['exp']:5} {r['x']:<5} {r['series']:<12} {r['per_h']:6.1f} ±{r['sd']:4.1f}  AMR {r['amr_busy']:5.1f}%  대기 {r['wait']}")


if __name__ == "__main__":
    main()
