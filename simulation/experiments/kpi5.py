"""KPI 5차 실험: 불량까지 켠 3라인 공장이 8시간 동안 멈추지 않는가. 그리고 3차에서 생산이 떨어진 원인은 변동인가 평균인가.

    python3 -m experiments.kpi5      # 1~2분 (코어 수만큼 나눠 돌림) → docs/kpi5/results.json

- 3차·4차는 라인 1개에 불량을 끄고 1시간만 쟀다. 불량 순번은 세 라인이 함께 쓰므로 라인 1개로는 나오지 않는 정지가 있었다.
- 공장: 3라인, 워밍업 15분 뒤 8시간, 시드 12개(라인 36개). 변동과 고장 가정은 4차와 같다. 불량은 시연 기본값인 9대마다 1대.
- 영구 정지: 끝날 때까지 30분 넘게 완성도 불량 배출도 없는 라인.
- 원인 확인: 예전 방식 · AMR 2대에서 랙 채우는 지연을 없음 / 평균값으로 고정 / MoRoOp에서 뽑기로 나눠 1시간씩, 시드 20개.
"""
from __future__ import annotations

import json
import os
import statistics as st
from multiprocessing import Pool
from pathlib import Path

from factory_twin import line3 as L

from .kpi3 import delays

OUT = Path(__file__).resolve().parent.parent / "docs" / "kpi5"
WARM, SHIFT, STUCK = 900.0, 8 * 3600.0, 1800.0
SEEDS, SEEDS_CAUSE = 12, 20
DELAYS: list[float] = []
# 이름: (불량 간격, 고장 간격, 관제 반응 시간)
FACTORY = {"불량만": (9, 0.0, None), "불량 + 고장, 관제 30초": (9, 1800.0, 30.0), "불량 + 고장, 관제 없음": (9, 1800.0, None),
           "불량 + 고장, 관제 30초, 예비 없음": (9, 1800.0, 30.0)}
CAUSE = ("지연 없음", "평균값으로 고정", "MoRoOp에서 뽑기")


def load():
    global DELAYS
    DELAYS = DELAYS or delays()
    return DELAYS


def factory(name, seed):
    ng, mtbf, react = FACTORY[name]
    d, dt, i = load(), 0.1, 0
    f = L.Factory(3, L.Params(ng_every=ng, op_spread=0.10, amr_mtbf=mtbf, react=react, spare="예비 없음" not in name,
                              load_delay=lambda r: r.choice(d)), seed)
    base, last = None, [(0, 0.0)] * 3
    while f.now < WARM + SHIFT:
        f.tick(dt)
        i += 1
        if base is None and f.now >= WARM:
            base = [(ln.finished, ln.ng_total) for ln in f.lines]
        if i % 10 == 0:
            for q, ln in enumerate(f.lines):
                n = ln.finished + ln.ng_total
                if n != last[q][0]:
                    last[q] = (n, f.now)
    h = SHIFT / 3600
    return [{"good": (ln.finished - b[0]) / h, "ng": (ln.ng_total - b[1]) / h, "stuck": f.now - t > STUCK, "last_h": round(t / 3600, 2)}
            for ln, b, (_, t) in zip(f.lines, base, last)]


def cause(name, seed):
    d = load()
    mean = st.mean(d)
    fn = {"지연 없음": None, "평균값으로 고정": lambda r: mean, "MoRoOp에서 뽑기": lambda r: r.choice(d)}[name]
    f = L.Factory(1, L.Params(n_amr=2, swap=False, ng_every=0, op_spread=0.10, load_delay=fn), seed)
    while f.now < WARM:
        f.tick(0.1)
    base = f.lines[0].finished
    while f.now < WARM + 3600:
        f.tick(0.1)
    return f.lines[0].finished - base


def one(job):
    kind, name, seed = job
    return kind, name, (factory if kind == "factory" else cause)(name, seed)


def main():
    jobs = [("factory", c, s) for c in FACTORY for s in range(SEEDS)] + [("cause", c, s) for c in CAUSE for s in range(SEEDS_CAUSE)]
    with Pool(int(os.environ.get("KPI_PROCS", 0)) or max(1, (os.cpu_count() or 4) - 2)) as pool:
        R = pool.map(one, jobs, chunksize=1)
    fac, cau = [], []
    for c in FACTORY:
        rows = [x for k, n, v in R if (k, n) == ("factory", c) for x in v]
        g = [x["good"] for x in rows]
        fac.append({"case": c, "lines": len(rows), "stuck": sum(x["stuck"] for x in rows), "good_per_h": round(st.mean(g), 1),
                    "sd": round(st.stdev(g), 1), "min": round(min(g), 1), "ng_per_h": round(st.mean(x["ng"] for x in rows), 1),
                    "stuck_last_h": sorted(x["last_h"] for x in rows if x["stuck"])})
    for c in CAUSE:
        v = [x for k, n, x in R if (k, n) == ("cause", c)]
        cau.append({"case": c, "n": len(v), "per_h": round(st.mean(v), 1), "sd": round(st.stdev(v), 1)})
    OUT.mkdir(parents=True, exist_ok=True)
    meta = {"warm_sec": WARM, "shift_sec": SHIFT, "seeds": SEEDS, "stuck_sec": STUCK, "delay_mean_sec": round(st.mean(delays()), 1)}
    (OUT / "results.json").write_text(json.dumps({"meta": meta, "factory": fac, "cause": cau}, ensure_ascii=False, indent=1))
    for r in fac + cau:
        print(r)


if __name__ == "__main__":
    main()
