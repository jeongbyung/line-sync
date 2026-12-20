"""공급 리드타임 예측기.

ml/train.py가 MoRoOp 키트 공급 job으로 학습한 모델(ml/artifacts/travel_model.joblib)을 불러온다.
예측값은 '공급 요청 → 도착' 리드타임(대기열 대기 + 운반)이다.
모델 파일이 없으면 240초로 대체하고, 출처를 "fallback"으로 표시한다.
"""

from functools import lru_cache

from django.conf import settings

FALLBACK_SEC = 240.0
FALLBACK_EXEC_SEC = 180.0
DEFAULT_KIT_QTY = 4   # MoRoOp 키트 구성품 수량 중앙값


@lru_cache(maxsize=1)
def _load():
    path = settings.ML_MODEL_PATH
    if not path.exists():
        return None
    try:
        import joblib

        return joblib.load(path)
    except Exception:
        # scikit-learn 버전이 달라 못 읽으면 대체값을 쓴다 → python ml/train.py로 다시 학습하면 해결
        return None


def reload_model():
    _load.cache_clear()


def build_features(part, now, queue_len):
    """웹에서 알 수 있는 값만 특징으로 쓴다(학습 때와 같은 이름)."""
    local = now.astimezone()
    return {
        "hour": local.hour + local.minute / 60,
        "queue_len": queue_len,
        "payload_qty": DEFAULT_KIT_QTY,
    }


def exec_sec():
    """출발 후 도착까지(실행) 시간. 학습 데이터의 실행 시간 중앙값."""
    bundle = _load()
    return float(bundle.get("exec_median_sec", FALLBACK_EXEC_SEC)) if bundle else FALLBACK_EXEC_SEC


def predict_travel_sec(part, now, queue_len):
    bundle = _load()
    if bundle is None:
        return FALLBACK_SEC, "fallback"
    feats = build_features(part, now, queue_len)
    try:
        import pandas as pd

        X = pd.DataFrame([feats])[bundle["features"]]
        sec = float(bundle["model"].predict(X)[0])
        return max(sec, 30.0), "model"
    except Exception:
        return float(bundle.get("median_sec", FALLBACK_SEC)), "fallback"
