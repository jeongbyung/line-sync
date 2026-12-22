"""docs/kpi4/results.json → docs/images/kpi4_control.png

    python3 -m experiments.plots4
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
S = json.loads((ROOT / "docs" / "kpi4" / "results.json").read_text())["summary"]
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
BLUE, GREY = "#2a78d6", "#b9b7b0"
plt.rcParams.update({
    "font.family": "NanumGothic", "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "axes.titlecolor": INK, "axes.titlesize": 11,
    "axes.spines.top": False, "axes.spines.right": False, "figure.facecolor": SURF, "axes.facecolor": SURF,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
})


def get(case, mtbf, react):
    return next(r for r in S if (r["case"], r["mtbf"], r["react"]) == (case, mtbf, react))


fig, (a, b) = plt.subplots(1, 2, figsize=(11.5, 3.9), gridspec_kw={"width_ratios": [1.15, 1]})
steps = [("예전\n(AMR 2대)", get("예전 방식 · AMR 2", 1800.0, None)), ("AMR만\n3대로", get("예전 방식 · AMR 3", 1800.0, None)),
         ("+ 랙 교환", get("랙 교환 · AMR 3", 1800.0, None)), ("+ 고장 관제", get("랙 교환 · AMR 3", 1800.0, 30.0))]
for i, (_, r) in enumerate(steps):
    a.bar(i, r["per_h"], width=0.56, color=BLUE if i == 3 else GREY)
    a.errorbar(i, r["per_h"], yerr=r["sd"], color=INK2, lw=1, capsize=3)
    a.annotate(f"{r['per_h']:.0f}", (i, r["per_h"] + r["sd"]), xytext=(0, 4), textcoords="offset points", ha="center", color=INK, fontsize=11)
a.set(ylim=(0, 150), ylabel="시간당 완성 도어")
a.set_xticks(range(4), [n for n, _ in steps])
a.set_title("AMR이 고장 나는 라인 1개의 생산량", loc="left")
rs = [get("랙 교환 · AMR 3", 1800.0, x) for x in (10.0, 30.0, 60.0, 120.0)]
b.errorbar([r["react"] for r in rs], [r["per_h"] for r in rs], yerr=[r["sd"] for r in rs], color=BLUE, lw=2, marker="o", ms=7, mec=SURF,
           mew=1.5, capsize=3, elinewidth=1)
for r in rs:
    b.annotate(f"{r['per_h']:.0f}", (r["react"], r["per_h"]), xytext=(0, -26), textcoords="offset points", ha="center", color=INK, fontsize=10)
for y, t in ((get("랙 교환 · AMR 3", 0.0, None)["per_h"], "고장이 없을 때"), (get("랙 교환 · AMR 3", 1800.0, None)["per_h"], "관제가 없을 때")):
    b.axhline(y, color=INK2, lw=1, ls=(0, (4, 3)))
    b.annotate(f"{t} {y:.0f}", (134, y), xytext=(0, 4), textcoords="offset points", ha="right", color=INK2, fontsize=9)
b.set(xlim=(0, 135), ylim=(0, 150), xticks=[10, 30, 60, 120], xlabel="고장이 난 뒤 관제자가 조치하기까지 (초)")
b.set_title("얼마나 빨리 반응해야 하나 (랙 교환 · AMR 3대)", loc="left")
fig.tight_layout()
fig.savefig(ROOT / "docs" / "images" / "kpi4_control.png", dpi=160)
