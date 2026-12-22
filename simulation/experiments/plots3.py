"""docs/kpi3/results.json → docs/images/kpi3_*.png (3라인 공장 실험 그래프)

    python3 -m experiments.plots3
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
S = json.loads((ROOT / "docs" / "kpi3" / "results.json").read_text())["summary"]
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
BLUE, ORANGE, GREEN = "#2a78d6", "#eb6834", "#1baf7a"
plt.rcParams.update({
    "font.family": "NanumGothic", "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "axes.titlecolor": INK, "axes.titlesize": 11,
    "axes.spines.top": False, "axes.spines.right": False, "figure.facecolor": SURF, "axes.facecolor": SURF,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
})


def draw(ax, exp, series, color, marker, dy=0):
    r = sorted((d for d in S if d["exp"] == exp and d["series"] == series), key=lambda d: d["x"])
    x, y = [d["x"] for d in r], [d["per_h"] for d in r]
    ax.errorbar(x, y, yerr=[d["sd"] for d in r], color=color, lw=2, marker=marker, ms=7, mec=SURF, mew=1.5, capsize=3, elinewidth=1,
                label=series)
    ax.annotate(series, (x[-1], y[-1]), xytext=(9, dy), textcoords="offset points", va="center", color=INK, fontsize=9)


fig, (a, b) = plt.subplots(1, 2, figsize=(11.5, 3.9))
draw(a, "amr", "변동 없음", INK2, "D", 5)
draw(a, "amr", "변동 있음", BLUE, "o", -6)
draw(a, "amr", "30분마다 5분 고장", ORANGE, "s")
a.set(xticks=[1, 2, 3, 4], xlim=(0.7, 5.3), ylim=(0, 145), xlabel="라인당 공급 AMR 대수", ylabel="시간당 완성 도어")
a.set_title("AMR 대수별 라인 1개의 생산량 (랙 용량은 지금 그대로)", loc="left")
draw(b, "rack", "AMR 3대", GREEN, "^", 6)
draw(b, "rack", "AMR 2대", BLUE, "o", -7)
b.set(xticks=[0.5, 0.75, 1.0, 1.25, 1.5], xlim=(0.42, 1.72), ylim=(0, 145), xlabel="부품 랙 용량 (지금 = 1.0)", ylabel="시간당 완성 도어")
b.set_xticklabels(["0.5", "0.75", "1.0\n(지금)", "1.25", "1.5"])
b.set_title("랙 용량별 라인 1개의 생산량 (변동 있음)", loc="left")
fig.tight_layout()
fig.savefig(ROOT / "docs" / "images" / "kpi3_supply.png", dpi=160)
