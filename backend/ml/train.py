"""공급 리드타임 예측 모델 학습 (WBS 2.3).

사용법: python ml/train.py            (먼저 prepare_moroop.py로 ml/data/moroop_jobs.csv 생성)

목표값: 공급 요청 → 완료 리드타임(lead_sec). MoRoOp에서 실행 시간(시작→완료)은 대부분 150~175초로 거의 일정하고,
지연은 요청 시점에 앞선 작업이 쌓여 있을 때(대기열) 생긴다. 그래서 실행 시간이 아니라 리드타임을 예측한다.

검증
- 교대 단위 9-fold 교차검증: 한 교대를 통째로 빼고 나머지로 학습 → 같은 교대의 비슷한 작업이 학습·평가에 섞이지 않는다.
- 기준선: 학습 데이터 리드타임 중앙값으로 모두 예측.
- 납기 지연 판정: 예측 리드타임 > 납기 창(요청→납기)이면 '지연'으로 보고 실제와 비교.
결과: ml/artifacts/travel_model.joblib (Django가 불러씀), ml/artifacts/metrics.json (발표 자료용)
"""

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import f1_score, mean_absolute_error, recall_score
from sklearn.model_selection import GroupKFold

BASE = Path(__file__).resolve().parent
DATA = BASE / "data" / "moroop_jobs.csv"
ART = BASE / "artifacts"
FEATURES = ["hour", "queue_len", "payload_qty"]
TARGET = "lead_sec"


def make_model():
    return GradientBoostingRegressor(loss="absolute_error", n_estimators=300, max_depth=3, learning_rate=0.05,
                                     subsample=0.8, random_state=42)


def main():
    df = pd.read_csv(DATA)
    # 극단값(상위 1%)은 정지·수동 개입일 가능성이 커서 학습에서 뺀다
    cap = df[TARGET].quantile(0.99)
    df = df[df[TARGET] <= cap].reset_index(drop=True)

    pred_m = np.zeros(len(df))
    pred_b = np.zeros(len(df))
    for tr, te in GroupKFold(n_splits=df["shift"].nunique()).split(df, groups=df["shift"]):
        train = df.iloc[tr]
        pred_m[te] = make_model().fit(train[FEATURES], train[TARGET]).predict(df.iloc[te][FEATURES])
        pred_b[te] = train[TARGET].median()

    y = df[TARGET].to_numpy()
    late = df["late"].to_numpy()
    late_m = (pred_m > df["due_window_sec"]).astype(int)
    late_b = (pred_b > df["due_window_sec"]).astype(int)
    mae_b, mae_m = mean_absolute_error(y, pred_b), mean_absolute_error(y, pred_m)

    metrics = {
        "data": "MoRoOp v1.1.0 (KTH, CC BY 4.0) — kit supply jobs",
        "rows_used": int(len(df)),
        "cap_sec_p99": round(float(cap), 1),
        "validation": f"교대 단위 {df['shift'].nunique()}-fold (GroupKFold)",
        "target": "요청→완료 리드타임(초)",
        "features": FEATURES,
        "lead_median_sec": round(float(np.median(y)), 1),
        "exec_median_sec": round(float(df["duration_sec"].median()), 1),
        "mae_baseline_sec": round(float(mae_b), 1),
        "mae_model_sec": round(float(mae_m), 1),
        "mae_improvement_pct": round(float((mae_b - mae_m) / mae_b * 100), 1),
        "late_rate": round(float(late.mean()), 3),
        "late_recall_baseline": round(float(recall_score(late, late_b, zero_division=0)), 3),
        "late_recall_model": round(float(recall_score(late, late_m, zero_division=0)), 3),
        "late_f1_baseline": round(float(f1_score(late, late_b, zero_division=0)), 3),
        "late_f1_model": round(float(f1_score(late, late_m, zero_division=0)), 3),
        "late_rate_by_queue": df.groupby(df["queue_len"].clip(upper=3))["late"].mean().round(3).to_dict(),
    }

    # 배포용 모델은 전체 데이터로 다시 학습
    model = make_model().fit(df[FEATURES], df[TARGET])
    metrics["feature_importance"] = dict(zip(FEATURES, [round(float(x), 3) for x in model.feature_importances_]))
    ART.mkdir(exist_ok=True)
    joblib.dump({"model": model, "features": FEATURES, "median_sec": metrics["lead_median_sec"],
                 "exec_median_sec": metrics["exec_median_sec"]}, ART / "travel_model.joblib")
    (ART / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
