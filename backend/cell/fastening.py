"""체결 완료(FASTENED)된 차량에 체결 결과를 만든다.

시뮬레이션은 '체결이 끝났다'는 이벤트만 보내고 토크 파형은 만들지 않는다. 그래서 PyScrew 실측 체결 1건을 골라
그 차량의 결과로 연결하고, 판정은 학습 모델(screw_ml)이 한다. 파형은 실측이지만 '이 차량의 체결'이라는 연결은
시연용이며, 화면에도 그렇게 표시한다.

고르는 규칙(재현되도록 난수를 쓰지 않는다): 투입 순서를 4로 나눈 나머지가 3이면 불량 조건, 아니면 정상 조건의 파형.
"""

from django.utils import timezone

from . import screw, screw_ml
from .models import FasteningResult, ScrewRun, WorkOrder

DEMO_FAULTY_CLASSES = ["202_broken-contact-surface", "205_different-material"]


def pick_run(sequence):
    if sequence % 4 == 3:
        qs = ScrewRun.objects.filter(condition="faulty", defect_class__in=DEMO_FAULTY_CLASSES)
    else:
        qs = ScrewRun.objects.filter(condition="normal", defect_class="001_control-group")
    ids = list(qs.order_by("id").values_list("id", flat=True))
    return ScrewRun.objects.get(pk=ids[sequence * 7 % len(ids)]) if ids else None


def record_result(work_order, fastened_at=None):
    """체결 결과가 없으면 만들고, 판정에 맞춰 작업지시 상태(체결 완료 / 재검토)를 맞춘다. 만들 수 없으면 None."""
    fast = FasteningResult.objects.filter(work_order=work_order).first()
    if fast is None:
        task = work_order.supply_tasks.filter(lot__isnull=False).select_related("lot").order_by("id").first()
        run = pick_run(work_order.sequence)
        if task is None or run is None:
            return None
        quality = screw_ml.assess_run(run)
        if quality is None:       # 모델 파일이 없으면 기준 곡선 편차로 판정한다
            limit = (screw.library() or {}).get("review_threshold")
            flagged = limit is not None and run.max_deviation > limit
        else:
            flagged = quality["flagged"]
        n = len(run.curve)
        fast = FasteningResult.objects.create(
            work_order=work_order, lot=task.lot, screw_run=run,
            final_torque=run.final_torque, final_angle=run.total_angle, max_deviation=run.max_deviation,
            judgement=FasteningResult.Judgement.REVIEW if flagged else FasteningResult.Judgement.OK,
            fastened_at=fastened_at or timezone.now(),
            curve=[[round(run.total_angle * i / (n - 1), 1), t] for i, t in enumerate(run.curve)],
        )
    status = WorkOrder.Status.REVIEW if fast.judgement == FasteningResult.Judgement.REVIEW else WorkOrder.Status.FASTENED
    if work_order.status != status:
        work_order.status = status
        work_order.save(update_fields=["status"])
    return fast
