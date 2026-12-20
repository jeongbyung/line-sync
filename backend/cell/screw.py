"""체결 파형: 기준 곡선 비교와 DTW 유사 사례 (WBS 2.4).

ml/prepare_pyscrew.py가 만든 ml/artifacts/screw_library.json을 쓴다. 파일이 없으면 None을 돌려주고,
화면에는 '라이브러리 없음'으로 표시한다.
"""

import json
from functools import lru_cache

import numpy as np
from django.conf import settings

LIBRARY_PATH = settings.BASE_DIR / "ml" / "artifacts" / "screw_library.json"

# 불량 유형 이름(PyScrew 폴더명) → 화면 표시용 한국어
CLASS_KO = {
    "001_control-group": "정상 대조군",
    "101_deformed-thread": "나사산 변형",
    "102_filed-screw-tip": "나사 끝 연마",
    "103_glued-screw-tip": "나사 끝 접착제",
    "104_coated-screw": "코팅된 나사",
    "105_worn-out-screw": "마모된 나사",
    "201_damaged-contact-surface": "접촉면 손상",
    "202_broken-contact-surface": "접촉면 파손",
    "203_metal-ring-upper-part": "상부 금속 링 끼임",
    "204_rubber-ring-upper-part": "상부 고무 링 끼임",
    "205_different-material": "다른 재질 부품",
    "301_plastic-pin-screw-hole": "나사 구멍 플라스틱 핀",
    "302_enlarged-screw-hole": "나사 구멍 확대",
    "303_less-glass-fiber": "유리섬유 함량 부족",
    "304_glued-screw-hole": "나사 구멍 접착제",
    "305_gap-between-parts": "부품 사이 틈",
    "401_surface-lubricant": "표면 윤활유",
    "402_surface-moisture": "표면 수분",
    "403_plastic-chip": "플라스틱 칩 끼임",
    "404_increased-temperature": "온도 상승",
    "405_decreased-temperature": "온도 저하",
    "501_increased-ang-velocity": "회전 속도 증가",
    "502_decreased-ang-velocity": "회전 속도 감소",
    "503_increased-torque": "토크 설정 증가",
    "504_decreased-torque": "토크 설정 감소",
}


def class_label(name):
    return CLASS_KO.get(name, name.split("_", 1)[-1].replace("-", " "))


@lru_cache(maxsize=1)
def library():
    """기준 곡선·재검토 기준·검증 지표 (ml/prepare_pyscrew.py 결과)."""
    if not LIBRARY_PATH.exists():
        return None
    return json.loads(LIBRARY_PATH.read_text(encoding="utf-8"))


def dtw(x, y, window=10):
    n, m = len(x), len(y)
    cost = np.full((n + 1, m + 1), np.inf)
    cost[0, 0] = 0.0
    for i in range(1, n + 1):
        lo, hi = max(1, i - window), min(m, i + window)
        xi = x[i - 1]
        for j in range(lo, hi + 1):
            cost[i, j] = abs(xi - y[j - 1]) + min(cost[i - 1, j], cost[i, j - 1], cost[i - 1, j - 1])
    return float(cost[n, m])


def torque_series(curve_points):
    """[[각도, 토크], ...] 또는 100점 토크 배열 → 100점 토크 배열."""
    arr = np.asarray(curve_points, float)
    if arr.ndim == 1:
        return arr if len(arr) == 100 else np.interp(np.linspace(0, 1, 100), np.linspace(0, 1, len(arr)), arr)
    if arr.ndim != 2 or len(arr) < 2:
        return None
    a = arr[:, 0] - arr[:, 0].min()
    return np.interp(np.linspace(0, a.max() or 1.0, 100), a, arr[:, 1])


@lru_cache(maxsize=1)
def _faulty_matrix():
    """DB의 불량 체결 곡선 행렬 (유사 사례 후보). 프로세스당 1번만 읽는다."""
    from .models import ScrewRun

    runs = list(ScrewRun.objects.filter(condition="faulty").exclude(defect_class="001_control-group")
                .values("id", "defect_class", "controller_result", "final_torque", "max_deviation", "curve"))
    if not runs:
        return [], np.zeros((0, 100))
    return runs, np.asarray([r["curve"] for r in runs], float)


def reset_cache():
    library.cache_clear()
    _faulty_matrix.cache_clear()


def similar_runs(series, k=3, exclude_id=None, prefilter=40):
    """유사 과거 불량 사례: 유클리드 거리로 후보를 줄이고 DTW로 순위를 매긴다."""
    runs, mat = _faulty_matrix()
    if not runs:
        return []
    d0 = np.sqrt(((mat - series) ** 2).sum(axis=1))
    order = np.argsort(d0)
    picked = []
    for idx in order[: prefilter + 5]:
        r = runs[idx]
        if r["id"] == exclude_id or d0[idx] < 1e-3:   # 같은 체결 기록은 제외
            continue
        picked.append((dtw(series, mat[idx]), r))
        if len(picked) >= prefilter:
            break
    picked.sort(key=lambda x: x[0])
    return [
        {"id": r["id"], "class": r["defect_class"], "class_label": class_label(r["defect_class"]), "dtw": round(d, 2),
         "controller": r["controller_result"], "final_torque": r["final_torque"], "max_dev": r["max_deviation"],
         "curve": r["curve"]}
        for d, r in picked[:k]
    ]


def compare(curve_points, k=3, exclude_id=None):
    """기준 곡선 대비 편차와 DTW 상위 k개 유사 사례."""
    lib = library()
    series = torque_series(curve_points)
    if lib is None or series is None:
        return None
    ref = np.asarray(lib["reference_curve"])
    diff = np.abs(series - ref)
    worst = int(np.argmax(diff))
    return {
        "reference_curve": lib["reference_curve"],
        "curve": [round(float(v), 3) for v in series],
        "review_threshold": lib["review_threshold"],
        "max_deviation": round(float(diff[worst]), 3),
        "worst_position_pct": round(worst / (len(series) - 1) * 100),
        "similar": similar_runs(series, k=k, exclude_id=exclude_id),
        "source": lib["source"],
    }
