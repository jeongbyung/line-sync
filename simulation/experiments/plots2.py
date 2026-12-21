"""docs/kpi2/results.json → docs/images/kpi2_*.png (2차 실험 그래프)"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "docs" / "images"
D = json.loads((ROOT / "docs" / "kpi2" / "results.json").read_text())
S = D["summary"]

INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
POL = ["kanban", "jis_seq", "jis_buffer", "kitting"]
NAME = {"kanban": "라인 옆 재고(칸반)", "jis_seq": "JIS 순차", "jis_buffer": "JIS 예측 호출+버퍼", "kitting": "키팅"}
COLOR = {"kanban": "#2a78d6", "jis_seq": "#eb6834", "jis_buffer": "#1baf7a", "kitting": "#eda100"}
MARK = {"kanban": "o", "jis_seq": "s", "jis_buffer": "^", "kitting": "D"}
plt.rcParams.update({
    "font.family": "NanumGothic", "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "axes.titlecolor": INK, "axes.titlesize": 11,
    "axes.spines.top": False, "axes.spines.right": False, "figure.facecolor": SURF, "axes.facecolor": SURF,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
})


def rows(exp, label=None):
    return sorted((d for d in S if d["exp"] == exp and (label is None or d["label"] == label)), key=lambda d: d["x"])


def line(ax, xs, ys, pol, label_end=True, dy=0):
    ax.plot(xs, ys, color=COLOR[pol], lw=2, marker=MARK[pol], ms=6, mec=SURF, mew=1.5, label=NAME[pol])
    if label_end:
        ax.annotate(NAME[pol], (xs[-1], ys[-1]), xytext=(8, dy), textcoords="offset points", va="center",
                    color=INK, fontsize=9)


def save(fig, name):
    fig.tight_layout()
    fig.savefig(IMG / name, dpi=160)
    plt.close(fig)


# 1. AMR 대수 → 라인 정지 (택트 240초) · 방식별 최소 AMR
fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.8), gridspec_kw={"width_ratios": [1.35, 1]})
offs = {"kanban": -6, "jis_seq": 4, "jis_buffer": 6, "kitting": -4}
for pol in POL:
    r = rows("fleet", f"{pol}|240")
    line(a1, [d["x"] for d in r], [d["stop_min_per_h"] for d in r], pol, label_end=False)
a1.axhline(1, color=INK2, lw=1, ls="--")
a1.text(12.3, 2.4, "목표: 셀당 정지 1분/시간 이하", color=INK2, fontsize=9)
a1.set_title("택트 240초 · AMR 대수별 라인 정지 (분/시간, 셀 평균)", loc="left")
a1.set_xlabel("AMR 대수"); a1.set_xticks([4, 6, 8, 10, 12, 14, 16, 20]); a1.set_xlim(3, 21); a1.set_ylim(0, 45)
a1.legend(frameon=False, loc="upper right", fontsize=9)

mf = D["min_fleet"]
takts = [180, 240, 300]
w = 0.2
for i, pol in enumerate(POL):
    for j, tk in enumerate(takts):
        n = mf.get(f"{pol}|{tk}")
        x = j + (i - 1.5) * w
        if n is None:
            a2.bar(x, 21, w * 0.9, color=SURF, edgecolor=COLOR[pol], hatch="///", lw=1)
            a2.text(x, 21.5, ">20", ha="center", fontsize=8, color=INK2)
        else:
            a2.bar(x, n, w * 0.9, color=COLOR[pol])
            a2.text(x, n + 0.5, str(n), ha="center", fontsize=8, color=INK)
a2.set_xticks(range(3), [f"택트 {t}초\n(셀당 {3600 // t}대/시간)" for t in takts])
a2.set_title("라인을 안 세우는 최소 AMR 대수", loc="left"); a2.set_ylim(0, 24); a2.grid(axis="x", visible=False)
a2.text(2.45, 22.5, "빗금 = 20대로도 못 맞춤", ha="right", fontsize=8, color=INK2)
save(fig, "kpi2_fleet.png")

# 2. 호출 여유: 라인 정지 vs 셀 입구 버퍼 (택트 240, AMR 16)
fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.4))
for pol in ("jis_buffer", "kitting"):
    r = rows("safety", pol)
    xs = [d["x"] for d in r]
    line(a1, xs, [d["stop_min_per_h"] for d in r], pol, dy=12 if pol == "jis_buffer" else -12)
    line(a2, xs, [d["slots_max_worst"] for d in r], pol, dy=6 if pol == "jis_buffer" else -6)
a1.axhline(1, color=INK2, lw=1, ls="--")
a1.set_title("호출 여유별 라인 정지 (분/시간)", loc="left"); a1.set_xlabel("호출 여유 (초)"); a1.set_xlim(-30, 930)
a2.set_title("셀 입구 버퍼 최대 점유 (칸, 최악 시드)", loc="left"); a2.set_xlabel("호출 여유 (초)"); a2.set_xlim(-30, 930)
a2.set_ylim(0, 10)
save(fig, "kpi2_safety.png")

# 3. 강건성: 고장 빈도 · 실측 변동 (택트 240, AMR 16)
fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.4), gridspec_kw={"width_ratios": [1.3, 1]})
order = [0, 3600, 1200, 600]
labels = ["고장 없음", "60분마다", "20분마다", "10분마다"]
for pol in POL:
    r = {d["x"]: d for d in rows("mtbf", pol)}
    line(a1, list(range(4)), [r[m]["attain_pct"] for m in order], pol, dy={"kitting": 0, "kanban": 4, "jis_buffer": -2,
                                                                         "jis_seq": -6}[pol])
a1.set_xticks(range(4), labels); a1.set_xlim(-0.3, 4.4); a1.set_ylim(80, 101)
a1.set_title("AMR 고장 빈도별 생산 달성률 (%, 고장 1회 5분)", loc="left")
for i, pol in enumerate(POL):
    r = {d["x"]: d for d in rows("variability", pol)}
    a2.barh(i, r[1]["stop_min_per_h"], 0.6, color=COLOR[pol])
    a2.text(r[1]["stop_min_per_h"] + 0.05, i, f"{r[0]['stop_min_per_h']:.2f} → {r[1]['stop_min_per_h']:.2f}",
            va="center", fontsize=9, color=INK)
a2.set_yticks(range(4), [NAME[p] for p in POL]); a2.invert_yaxis(); a2.grid(axis="y", visible=False)
a2.set_xlim(0, 2.8)
a2.set_title("실측 운반 변동을 넣었을 때 라인 정지 (분/시간)", loc="left")
save(fig, "kpi2_robust.png")
print("saved", sorted(p.name for p in IMG.glob("kpi2_*.png")))
