"""PyScrew s04 체결 파형 → 기준 곡선·이상 점수·유사 사례 라이브러리 (WBS 2.2·2.4).

사용법
    python ml/prepare_pyscrew.py <s04_variations-in-assembly-conditions-2.zip 경로>

PyScrew s04: 조립 조건 변화 25종(대조군 1 + 불량 유형 24) × 정상/불량 각 100건 = 5,000건, CC BY 4.0.
West, N., Deuse, J. Industrial screw driving dataset collection, Zenodo (https://zenodo.org/records/23853641)
원본 zip은 저장소에 올리지 않는다. 결과물:
- cell/fixtures/pyscrew_runs.json : 체결 5,000건 (100점 곡선 포함) → loaddata
- ml/artifacts/screw_library.json : 기준 곡선, 재검토 기준, 검증 지표

계산
1. 각 체결의 모든 단계를 이어 붙여 각도-토크 곡선을 만들고, 각도를 0~1로 정규화해 100점으로 다시 샘플링한다.
2. 기준 곡선 = 대조군(001_control-group) 정상 체결의 점별 중앙값.
3. 이상 점수 = 기준 곡선과의 최대 절대 편차(Nm). 재검토 기준 = 대조군 정상 체결 점수의 99% 분위수.
4. 유사 사례(웹) = DB의 체결 기록 중 DTW 거리가 가장 가까운 불량 체결 (cell/screw.py).
"""

import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent / "artifacts" / "screw_library.json"
FIXTURE = Path(__file__).resolve().parent.parent / "cell" / "fixtures" / "pyscrew_runs.json"
N_POINTS = 100
CONTROL = "001_control-group"


def run_curve(record):
    """체결 1건 → (정규화 각도 100점의 토크, 최종 체결 토크, 총 회전각).
    최종 체결 토크는 마지막 단계의 최대 토크다(마지막 샘플은 공구가 풀리며 0 근처로 떨어진다)."""
    torques, angles = [], []
    steps = record["tightening steps"]
    last = np.asarray(steps[-1]["graph"]["torque values"], float) if steps else np.array([])
    for step in steps:
        g = step["graph"]
        torques.extend(g["torque values"])
        angles.extend(g["angle values"])
    t = np.asarray(torques, float)
    a = np.asarray(angles, float)
    if t.size < 5:
        return None
    a = a - a.min()
    total = float(a.max()) or 1.0
    order = np.argsort(a, kind="stable")
    grid = np.linspace(0, total, N_POINTS)
    curve = np.interp(grid, a[order], t[order])
    return curve, float(last.max() if last.size else t.max()), total


def dtw(x, y, window=10):
    """Sakoe-Chiba 창을 둔 DTW 거리 (100점이라 파이썬으로 충분)."""
    n, m = len(x), len(y)
    cost = np.full((n + 1, m + 1), np.inf)
    cost[0, 0] = 0
    for i in range(1, n + 1):
        lo, hi = max(1, i - window), min(m, i + window)
        for j in range(lo, hi + 1):
            d = abs(x[i - 1] - y[j - 1])
            cost[i, j] = d + min(cost[i - 1, j], cost[i, j - 1], cost[i - 1, j - 1])
    return float(cost[n, m])


def load(src: Path):
    with zipfile.ZipFile(src) as z:
        names = z.namelist()
        label_name = next((n for n in names if n.endswith("labels.csv")), None)
        if not label_name:
            sys.exit("labels.csv를 찾지 못했습니다.")
        root = label_name[: -len("labels.csv")]
        labels = pd.read_csv(io.BytesIO(z.read(label_name)))
        rows = []
        for r in labels.itertuples():
            path = f"{root}json/{r.class_value}/{r.file_name}"
            if path not in names:
                continue
            res = run_curve(json.loads(z.read(path)))
            if res is None:
                continue
            curve, final_t, total_a = res
            rows.append({"class": r.class_value, "condition": r.scenario_condition, "controller": r.workpiece_result,
                         "workpiece_id": str(r.workpiece_id), "file": r.file_name,
                         "final_torque": final_t, "total_angle": total_a, "curve": curve})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    args = ap.parse_args()
    rows = load(args.src)
    print(f"체결 {len(rows)}건 읽음")

    control = [r for r in rows if r["class"] == CONTROL and r["condition"] == "normal"]
    if not control:
        control = [r for r in rows if r["condition"] == "normal"]
    ref = np.median(np.stack([r["curve"] for r in control]), axis=0)
    for r in rows:
        r["max_dev"] = float(np.max(np.abs(r["curve"] - ref)))
    threshold = float(np.quantile([r["max_dev"] for r in control], 0.99))

    # 기준으로 불량을 얼마나 잡는지 (발표용 지표)
    normal = [r for r in rows if r["condition"] == "normal"]
    faulty = [r for r in rows if r["condition"] == "faulty"]
    flag_normal = np.mean([r["max_dev"] > threshold for r in normal])
    flag_faulty = np.mean([r["max_dev"] > threshold for r in faulty])
    ctrl_faulty = np.mean([r["controller"] == "NOK" for r in faulty])
    by_class = (pd.DataFrame([{"class": r["class"], "flag": r["max_dev"] > threshold} for r in faulty])
                .groupby("class")["flag"].mean().round(3).to_dict())

    # 체결 5,000건 전체를 Django fixture로 저장 (python manage.py loaddata pyscrew_runs)
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    fixture = [{
        "model": "cell.screwrun", "pk": i,
        "fields": {"run_id": f'{r["class"]}/{r["file"]}', "defect_class": r["class"], "condition": r["condition"],
                   "controller_result": r["controller"], "workpiece_id": r["workpiece_id"],
                   "final_torque": round(r["final_torque"], 3), "total_angle": round(r["total_angle"], 1),
                   "max_deviation": round(r["max_dev"], 3), "curve": [round(float(v), 3) for v in r["curve"]]},
    } for i, r in enumerate(rows, start=1)]
    FIXTURE.write_text(json.dumps(fixture, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"fixture 저장: {FIXTURE} ({len(fixture)}건)")

    out = {
        "source": "PyScrew s04 variations-in-assembly-conditions-2 (West & Deuse, Zenodo, CC BY 4.0)",
        "n_points": N_POINTS,
        "reference_curve": [round(float(v), 3) for v in ref],
        "review_threshold": round(threshold, 3),
        "metrics": {
            "runs": len(rows), "control_normal_runs": len(control),
            "review_rate_on_normal": round(float(flag_normal), 3),
            "review_rate_on_faulty": round(float(flag_faulty), 3),
            "controller_nok_rate_on_faulty": round(float(ctrl_faulty), 3),
            "review_rate_on_faulty_by_class": by_class,
        },
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out["metrics"], ensure_ascii=False, indent=2))
    print(f"재검토 기준(최대 편차) {threshold:.3f} Nm → {OUT}")


if __name__ == "__main__":
    main()
