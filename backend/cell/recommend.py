"""추천 (F1301): 사용자가 '다음에 확인할 작업'을 추천한다.

1) 납기 지연 위험 공급 건 — 납기 여유가 작은 순. 근거: 여유, 예상 리드타임(MoRoOp 학습 모델), AMR 상태, 대기열 순번.
2) 체결 재검토 건 — 기준 곡선 대비 최대 편차가 큰 순. 근거: 최대 편차, 최종 토크, DTW로 찾은 가장 비슷한 과거 불량 유형.
3) 다음 확인 작업(개인화) — 1)·2)와 대기(HOLD)를 하나의 점수로 합치고, 로그인한 사용자의 관심 항목과 맞으면 가산.
   점수 = 위험 가중치(위험 3 / 주의 2) + 긴급도(지연 10분당 +1, 최대 편차/위험 기준) + 관심 가산(+1)
"""

from django.utils import timezone

from . import screw, screw_ml
from .models import FasteningResult, Interest, SupplyTask, WorkOrder
from .services import ACTIVE_STATUSES, ranked_pending, risk_level, slack_sec

RISK_WEIGHT = {"danger": 3.0, "warn": 2.0, "ok": 0.0}
SOURCE_LABEL = {"model": "MoRoOp 학습 모델", "rmf": "관제 보고", "fallback": "대체값"}


def supply_risk(now=None, limit=10):
    now = now or timezone.now()
    tasks = list(SupplyTask.objects.filter(status__in=[SupplyTask.Status.PENDING, *ACTIVE_STATUSES])
                 .select_related("work_order", "part", "lot"))
    queue_rank = {t.pk: i + 1 for i, t in enumerate(ranked_pending(now))}
    rows = []
    for t in sorted(tasks, key=lambda x: slack_sec(x, now)):
        s = slack_sec(t, now)
        reasons = [
            f"납기 여유 {s / 60:.1f}분",
            f"{'예상 리드타임' if t.status == SupplyTask.Status.PENDING else '남은 운반'} {t.predicted_travel_sec / 60:.1f}분"
            f"({SOURCE_LABEL.get(t.prediction_source, t.prediction_source)})",
        ]
        if t.status == SupplyTask.Status.PENDING:
            reasons.append(f"배차 대기열 {queue_rank.get(t.pk)}번째")
        else:
            reasons.append(f"{t.amr_id} {t.get_status_display()}")
        if t.priority_boost:
            reasons.append("담당자가 우선순위 올림")
        rows.append({
            "kind": "supply",
            "id": t.pk,
            "code": f"ST-{t.pk}",
            "work_order": t.work_order.code,
            "vehicle_no": t.work_order.vehicle_no,
            "title": f"{t.work_order.vehicle_no} {t.part.name} 공급",
            "part_no": t.part.part_no,
            "slack_sec": round(s),
            "risk": risk_level(s),
            "reasons": reasons,
        })
    return rows[:limit]


def _danger_deviation():
    """편차가 재검토 기준의 1.5배 이상이면 '위험'. 라이브러리가 없으면 합성 곡선 기준 1.0."""
    lib = screw.library()
    return lib["review_threshold"] * 1.5 if lib else 1.0


def fastening_review(limit=10):
    rows = []
    danger = _danger_deviation()
    qs = FasteningResult.objects.filter(judgement=FasteningResult.Judgement.REVIEW).select_related("work_order", "lot")
    candidates = [(f, screw_ml.assess_fastening(f) if f.screw_run_id else None) for f in qs.select_related("screw_run")]
    candidates.sort(key=lambda pair: (pair[1] is not None, pair[1]["score"] if pair[1] else pair[0].max_deviation), reverse=True)
    for f, quality in candidates[:limit]:
        near = _nearest_defect(f)
        rows.append({
            "similar_class": near["class"] if near else None,
            "kind": "fastening",
            "id": f.work_order_id,
            "code": f.work_order.code,
            "work_order": f.work_order.code,
            "vehicle_no": f.work_order.vehicle_no,
            "title": f"{f.work_order.vehicle_no} 체결 재검토 (로트 {f.lot.lot_no})",
            "max_deviation": f.max_deviation,
            "quality_ai": quality,
            "risk": "danger" if (quality["score"] >= .90 if quality else f.max_deviation >= danger) else "warn",
            "reasons": ([f"ML 불량 위험 점수 {quality['score']:.3f}"] if quality else ["시연용 기존 판정"]) + [f"최대 편차 {f.max_deviation:.2f}", f"최종 토크 {f.final_torque:.2f}Nm", f"각도 {f.final_angle:.0f}°"],
        })
    return rows


def _interests(user):
    if user is None or not getattr(user, "is_authenticated", False):
        return set(), set()
    rows = list(Interest.objects.filter(user=user).values_list("kind", "value"))
    return {v for k, v in rows if k == "part"}, {v for k, v in rows if k == "defect"}


def _nearest_defect(fast):
    """재검토 체결과 DTW로 가장 비슷한 과거 불량 유형 (없으면 None)."""
    similar = screw.similar_runs(screw.torque_series(fast.curve), k=1,
                                 exclude_id=fast.screw_run_id) if fast.curve else []
    return similar[0] if similar else None


def past_action_cases(work_order, limit=3):
    """유사 사례 조치 추천 (F08): 우리 셀에서 재검토·재체결했던 다른 차량 중 파형이 비슷한 순으로, 당시 남긴 기록과 함께.

    PyScrew 공개 데이터에는 조치 기록이 없어서, 조치는 이 서비스에 쌓인 ActionNote에서 찾는다.
    체결 뒤에 남긴 조치·재검토 사유만 쓴다 (체결 전 '우선순위 조정' 같은 공급 조치는 체결과 관계없다).
    """
    fast = getattr(work_order, "fastening", None)
    series = screw.torque_series(fast.curve) if fast and fast.curve else None
    if series is None:
        return []
    others = (FasteningResult.objects.exclude(judgement=FasteningResult.Judgement.OK).exclude(work_order=work_order)
              .select_related("work_order", "screw_run").prefetch_related("work_order__notes__author"))
    rows = []
    for f in others:
        notes = [n for n in f.work_order.notes.all()
                 if n.category in ("action", "review") and n.created_at >= f.fastened_at]
        curve = screw.torque_series(f.curve) if notes and f.curve else None
        if curve is None:
            continue
        rows.append({
            "work_order": f.work_order.code, "vehicle_no": f.work_order.vehicle_no,
            "judgement": f.judgement, "judgement_label": f.get_judgement_display(),
            "defect_label": screw.class_label(f.screw_run.defect_class) if f.screw_run else None,
            "dtw": round(screw.dtw(series, curve), 2),
            "notes": [{"category_label": n.get_category_display(), "content": n.content,
                       "author": n.author.first_name or n.author.username, "created_at": n.created_at}
                      for n in sorted(notes, key=lambda n: n.created_at)],
        })
    return sorted(rows, key=lambda r: r["dtw"])[:limit]


def next_checks(now=None, limit=5, user=None):
    now = now or timezone.now()
    my_parts, my_defects = _interests(user)
    items = []
    for r in supply_risk(now, limit=20):
        if r["risk"] == "ok":
            continue
        # 여유가 적을수록 점수 상승 (여유 −10분이면 +1)
        r["score"] = RISK_WEIGHT[r["risk"]] + max(0.0, -r["slack_sec"] / 600)
        if r["part_no"] in my_parts:
            r["score"] += 1.0
            r["reasons"].append(f"내 관심 부품 {r['part_no']}")
            r["personal"] = True
        r["score"] = round(r["score"], 2)
        items.append(r)
    for r in fastening_review(limit=20):
        r["score"] = RISK_WEIGHT[r["risk"]] + (r["quality_ai"]["score"] if r.get("quality_ai") else min(r["max_deviation"] / _danger_deviation(), 2) / 2)
        if r.get("similar_class"):
            r["reasons"].append(f"유사 과거 불량: {screw.class_label(r['similar_class'])}")
            if r["similar_class"] in my_defects:
                r["score"] += 1.0
                r["reasons"].append("내 관심 불량 유형")
                r["personal"] = True
        r["score"] = round(r["score"], 2)
        items.append(r)
    for w in WorkOrder.objects.filter(status=WorkOrder.Status.HOLD):
        items.append({
            "kind": "hold", "id": w.pk, "code": w.code, "work_order": w.code, "vehicle_no": w.vehicle_no,
            "title": f"{w.vehicle_no} 체결 대기", "risk": "danger", "score": 3.5, "reasons": [w.hold_reason],
        })
    return sorted(items, key=lambda x: -x["score"])[:limit]
