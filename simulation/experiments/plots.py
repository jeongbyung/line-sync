"""docs/kpi/results.json → docs/images/kpi_*.png"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "docs" / "images"
S = json.loads((ROOT / "docs" / "kpi" / "results.json").read_text())["summary"]

BLUE, ORANGE = "#2a78d6", "#eb6834"
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
plt.rcParams.update({
    "font.family": "NanumGothic", "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "axes.titlecolor": INK, "axes.titlesize": 11,
    "axes.spines.top": False, "axes.spines.right": False, "figure.facecolor": SURF, "axes.facecolor": SURF,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
})


def rows(exp):
    return [d for d in S if d["exp"] == exp]


def hbars(ax, labels, vals, sds, title, fmt, highlight=None, xmax=None):
    y = range(len(labels))[::-1]
    colors = [BLUE if (highlight is None or i in highlight) else "#a9c6ec" for i in range(len(labels))]
    ax.barh(list(y), [v or 0 for v in vals], color=colors, height=0.6, xerr=sds, error_kw={"ecolor": INK2, "lw": 1, "capsize": 2})
    ax.set_yticks(list(y), labels)
    ax.grid(axis="y", visible=False)
    ax.set_title(title, loc="left")
    for yi, v, sd in zip(y, vals, sds):
        if v is None:
            continue
        ax.text(v + (sd or 0) + (xmax or max(v or 0 for v in vals)) * 0.02, yi, fmt(v), va="center", color=INK, fontsize=9)
    ax.set_xlim(0, (xmax or max(v or 0 for v in vals)) * 1.18)


def save(fig, name):
    fig.tight_layout()
    fig.savefig(IMG / name, dpi=160)
    plt.close(fig)


# 1. 생산 방식 · JIS 요청 시점
m = rows("mode")
fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.4), sharey=True, gridspec_kw={"width_ratios": [1.2, 1]})
lab = [d["label"] for d in m]
hbars(a1, lab, [d["finished_per_h"] for d in m], [d["finished_per_h_sd"] for d in m],
      "완성품 / 시간", lambda v: f"{v:.1f}", highlight={3, 4})
hbars(a2, lab, [d["jis_bad_pct"] if d["label"] != "직렬 라인" else None for d in m], [0] * len(m),
      "JIS 순서 어긋난 도착 (%)", lambda v: f"{v:.1f}%", highlight={3, 4}, xmax=80)
a2.text(2, len(m) - 1, "해당 없음", va="center", color=INK2, fontsize=9)
save(fig, "kpi_mode.png")

# 2. AMR 대수
f = rows("fleet")
fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.4))
for gate, c, name in (("JIS delivered", BLUE, "JIS 도착 기준"), ("JIS eta", ORANGE, "JIS ETA 기준")):
    pts = sorted((d["x"], d["finished_per_h"], d["amr_util_pct"]) for d in f if d["label"] == gate)
    xs = [p[0] for p in pts]
    a1.plot(xs, [p[1] for p in pts], color=c, lw=2, marker="o", ms=5, label=name)
    a2.plot(xs, [p[2] for p in pts], color=c, lw=2, marker="o", ms=5, label=name)
    a1.annotate(name, (xs[-1], pts[-1][1]), xytext=(6, 0), textcoords="offset points", va="center", color=INK, fontsize=9)
a1.set_title("완성품 / 시간", loc="left"); a1.set_xlabel("AMR 대수"); a1.set_xlim(3, 24)
for ax in (a1, a2):
    ax.set_xticks([4, 6, 8, 10, 12, 16, 20])
a2.set_title("AMR 가동률 (%)", loc="left"); a2.set_xlabel("AMR 대수"); a2.set_ylim(0, 100)
a2.legend(frameon=False, loc="lower left")
save(fig, "kpi_fleet.png")

# 3. 배차 규칙 · 4. 외란
fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.0))
d3 = rows("dispatch")
hbars(a1, [d["label"] for d in d3], [d["finished_per_h"] for d in d3], [d["finished_per_h_sd"] for d in d3],
      "배차 규칙별 완성품 / 시간", lambda v: f"{v:.1f}", highlight={0, 2})
d5 = rows("disturb")
hbars(a2, [d["label"] for d in d5], [d["finished_per_h"] for d in d5], [d["finished_per_h_sd"] for d in d5],
      "외란별 완성품 / 시간", lambda v: f"{v:.1f}")
save(fig, "kpi_dispatch_disturb.png")
print("saved", sorted(p.name for p in IMG.glob("kpi_*.png")))
