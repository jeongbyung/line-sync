"""PyScrew quality model: same feature extraction for training and serving."""
import json
from functools import lru_cache
from pathlib import Path
import joblib
import numpy as np
from threadpoolctl import threadpool_limits

ARTIFACT = Path(__file__).resolve().parents[1] / "ml" / "artifacts" / "screw_model.joblib"
METRICS = ARTIFACT.with_name("screw_metrics.json")


def features(curves, torque, angle, ref):
    c = np.asarray(curves, dtype=float).reshape(-1, 100)
    d = c - np.asarray(ref)
    f = [np.asarray(torque), np.asarray(angle), np.abs(d).max(1), np.abs(d).mean(1),
         np.sqrt((d*d).mean(1)), c.max(1), c.argmax(1), np.trapezoid(c, axis=1)]
    for idx in np.array_split(np.arange(100), 10):
        s = c[:, idx]
        f.extend([s.mean(1), s.std(1), s.max(1), s[:, -1]-s[:, 0]])
    return np.column_stack([c, *f])


@lru_cache(maxsize=1)
def load():
    if not ARTIFACT.exists():
        return None
    return joblib.load(ARTIFACT)


@lru_cache(maxsize=1)
def metrics():
    return json.loads(METRICS.read_text(encoding="utf-8")) if METRICS.exists() else None


def describe(score, threshold):
    return {"score": float(score), "threshold": float(threshold),
            "flagged": bool(score > threshold), "source": "ml", "model": "HistGradientBoosting"}


def assess(curve, final_torque, total_angle):
    from .screw import torque_series
    m = load()
    try:
        s = torque_series(curve)
        if m is None or s is None or not np.isfinite([final_torque, total_angle]).all() or total_angle <= 0:
            return None
        x = features([s], [final_torque], [total_angle], m["reference"])
        if not np.isfinite(x).all():
            return None
        # 한 건 판정에 코어 수만큼 스레드를 띄우면, 시뮬레이션과 CPU를 나눠 쓸 때 서로 기다리느라 수 초가 걸린다
        with threadpool_limits(limits=1, user_api="openmp"):
            return describe(m["model"].predict_proba(x)[0, 1], m["threshold"])
    except (ValueError, TypeError, IndexError):
        return None


def assess_run(run):
    return assess(run.curve, run.final_torque, run.total_angle)


def assess_fastening(f):
    if f.screw_run_id:
        return assess_run(f.screw_run)
    return assess(f.curve, f.final_torque, f.final_angle)


def flagged_ids(qs):
    """Batch score real records; labels and controller result never enter features."""
    m = load()
    if m is None:
        return None
    rows = list(qs.values_list("pk", "curve", "final_torque", "total_angle"))
    if not rows:
        return []
    valid = [r for r in rows if len(r[1]) == 100 and r[3] > 0]
    if not valid:
        return []
    ids, curves, torque, angle = zip(*valid)
    scores = m["model"].predict_proba(features(curves, torque, angle, m["reference"]))[:, 1]
    return [i for i, s in zip(ids, scores) if s > m["threshold"]]


def refresh_result(f):
    """AI review is advisory; preserve human-confirmed NG / retightened decisions and HOLD."""
    from .models import FasteningResult, WorkOrder
    result = assess_fastening(f)
    if result is None or f.judgement not in (FasteningResult.Judgement.OK, FasteningResult.Judgement.REVIEW):
        return result
    f.judgement = FasteningResult.Judgement.REVIEW if result["flagged"] else FasteningResult.Judgement.OK
    f.save(update_fields=["judgement"])
    wo = f.work_order
    if wo.status in (WorkOrder.Status.FASTENED, WorkOrder.Status.REVIEW):
        wo.status = WorkOrder.Status.REVIEW if result["flagged"] else WorkOrder.Status.FASTENED
        wo.save(update_fields=["status"])
    return result
