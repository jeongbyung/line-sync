"""KPI 4차 실험: 공급 병목은 랙 교환으로, 고장으로 멈추는 시간은 관제로 줄이면 라인 하나가 얼마나 더 만드는가.

    python3 -m experiments.kpi4      # 약 30초 (코어 수만큼 나눠 돌림) → docs/kpi4/results.json

- 라인 하나만 돌린다(라인끼리 나누는 것이 없다). 변동 조건은 3차와 같다: 작업 시간 표준편차 10%, 랙 채우기에 MoRoOp 실측 지연.
- 고장: AMR 한 대가 평균 30분마다 고장, 그 가운데 30%는 원격으로 풀리지 않는다 (둘 다 가정).
- 관제 없음: 5분 뒤 현장에서 발견해 복구 (가정). 관제 있음: 반응 시간 뒤 원격 재시도, 실패하면 같은 시간 뒤 현장 출동.
  정비원 도착 45초, 수동 운전 1m/s, 정비 3분 (가정).
- 워밍업 15분 뒤 1시간, 시드 40개.
"""
from __future__ import annotations

import json
import os
import statistics as st
from multiprocessing import Pool
from pathlib import Path

from factory_twin import line3 as L

from .kpi3 import delays

OUT = Path(__file__).resolve().parent.parent / "docs" / "kpi4"
WARM, SPAN, SEEDS = 900.0, 3600.0, 40
DELAYS: list[float] = []
# 이름: (AMR 대수, 랙 교환, 고장 간격, 관제 반응 시간)
CASES = {
    "예전 방식 · AMR 2": (2, False), "예전 방식 · AMR 3": (3, False), "랙 교환 · AMR 2": (2, True), "랙 교환 · AMR 3": (3, True),
}


def one(job):
    name, amr, swap, mtbf, react, seed = job
    global DELAYS
    DELAYS = DELAYS or delays()
    f = L.Factory(1, L.Params(n_amr=amr, swap=swap, ng_every=0, op_spread=0.10, amr_mtbf=mtbf, react=react,
                              load_delay=lambda r: r.choice(DELAYS)), seed)
    ln, dt = f.lines[0], 0.1
    while f.now < WARM:
        f.tick(dt)
    base = ln.finished
    while f.now < WARM + SPAN:
        f.tick(dt)
    stops = [x.stop_sec for x in f.faults if x.stop_sec is not None and x.t0 >= WARM]
    return name, mtbf, react, (ln.finished - base) / SPAN * 3600, stops


def main():
    jobs = []
    for name, (amr, swap) in CASES.items():
        for mtbf, react in ((0.0, None), (1800.0, None), (1800.0, 30.0)):
            jobs += [(name, amr, swap, mtbf, react, s) for s in range(SEEDS)]
    for react in (10.0, 60.0, 120.0):                    # 얼마나 빨리 반응해야 하는가
        jobs += [("랙 교환 · AMR 3", 3, True, 1800.0, react, s) for s in range(SEEDS)]
    with Pool(max(1, (os.cpu_count() or 4) - 2)) as pool:
        R = pool.map(one, jobs, chunksize=2)
    groups: dict = {}
    for name, mtbf, react, v, stops in R:
        groups.setdefault((name, mtbf, react), []).append((v, stops))
    out = []
    for (name, mtbf, react), rs in groups.items():
        v, stops = [r[0] for r in rs], [s for r in rs for s in r[1]]
        out.append({"case": name, "mtbf": mtbf, "react": react, "n": len(v), "per_h": round(st.mean(v), 1), "sd": round(st.stdev(v), 1),
                    "min": round(min(v), 1), "stop_avg": round(st.mean(stops), 1) if stops else None, "faults": len(stops)})
    OUT.mkdir(parents=True, exist_ok=True)
    meta = {"warm_sec": WARM, "span_sec": SPAN, "seeds": SEEDS, "op_spread": 0.10, "hard_ratio": L.Params.hard_ratio,
            "unattended_sec": L.Params.amr_mttr, "call_sec": L.Params.call_sec, "repair_sec": L.Params.repair_sec}
    (OUT / "results.json").write_text(json.dumps({"meta": meta, "summary": out}, ensure_ascii=False, indent=1))
    for r in out:
        how = "고장 없음" if not r["mtbf"] else "관제 없음" if r["react"] is None else f"관제 {r['react']:.0f}초"
        print(f"{r['case']:16} {how:10} {r['per_h']:6.1f} ±{r['sd']:4.1f} (최소 {r['min']:.0f})  평균 정지 {r['stop_avg']}초 / {r['faults']}건")


if __name__ == "__main__":
    main()
