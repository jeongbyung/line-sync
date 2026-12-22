"""공급 요청 생성·납기 여유·배차 로직.

역할 분담 원칙(README 2장)
- Django: 어떤 공급 요청을 먼저, 어디로 보낼지 결정한다.
- Open-RMF: 어느 AMR이 어떤 경로로 갈지 결정한다.
RMF가 순서를 바꾸지 않도록, AMR이 빌 때마다 1순위 요청만 보낸다.
"""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import EquipmentEvent, Lot, Part, SupplyTask, WorkOrder
from .predictor import exec_sec, predict_travel_sec

# 위험 등급 기준(초): 여유 < 0 → 위험, 여유 < 5분 → 주의
RISK_DANGER_SEC = 0
RISK_WARN_SEC = 300
# 공정 도착 몇 분 전까지 부품이 와야 하는지
REQUIRED_LEAD_MIN = 3

ACTIVE_STATUSES = [SupplyTask.Status.DISPATCHED, SupplyTask.Status.ARRIVED]


def expected_arrival(task, now=None):
    """예상 도착 시각.
    - 배차 대기: 요청 시각 + 예측 리드타임. 단, 지금 바로 출발해도 실행 시간은 걸리므로 그보다 이를 수는 없다.
    - 운반 중: 출발 시각 + 남은 운반 시간(predicted_travel_sec, 배차 때 실행 시간으로 바뀜).
    """
    now = now or timezone.now()
    if task.status == SupplyTask.Status.PENDING:
        requested = task.created_at or now
        return max(requested + timedelta(seconds=task.predicted_travel_sec), now + timedelta(seconds=exec_sec()))
    start = task.dispatched_at or now
    return start + timedelta(seconds=task.predicted_travel_sec)


def slack_sec(task, now=None):
    """납기 여유(초) = 부품 필요 시각 − 예상 도착 시각. 이미 도착했으면 실제 도착 기준."""
    now = now or timezone.now()
    if task.arrived_at:
        return (task.required_at - task.arrived_at).total_seconds()
    return (task.required_at - expected_arrival(task, now)).total_seconds()


def risk_level(slack):
    if slack < RISK_DANGER_SEC:
        return "danger"
    if slack < RISK_WARN_SEC:
        return "warn"
    return "ok"


def priority_key(task, now=None):
    """정렬 키: 수동 가산이 큰 것 먼저, 그다음 납기 여유가 작은 것 먼저."""
    return (-task.priority_boost, slack_sec(task, now))


def queue_length(now=None):
    return SupplyTask.objects.filter(status__in=[SupplyTask.Status.PENDING, *ACTIVE_STATUSES]).count()


@transaction.atomic
def generate_supply_requests(now=None):
    """투입 순서·부품표·공정 앞 재고를 보고 부족한 부품의 공급 요청을 만든다."""
    now = now or timezone.now()
    created = []
    orders = WorkOrder.objects.filter(status=WorkOrder.Status.REQUESTED).order_by("sequence")
    for wo in orders:
        from_lineside = {e.payload.get("part_no") for e in wo.events.filter(event_type="LINESIDE_USED")}
        for part in Part.objects.filter(car_type=wo.car_type):
            if SupplyTask.objects.filter(work_order=wo, part=part).exclude(status=SupplyTask.Status.CANCELLED).exists():
                continue
            if part.part_no in from_lineside:
                continue
            if part.lineside_qty > 0:
                # 공정 앞 재고로 충당. 이벤트로 남겨서 다시 눌러도 같은 차량 몫을 또 빼지 않는다
                part.lineside_qty -= 1
                part.save(update_fields=["lineside_qty"])
                EquipmentEvent.objects.create(work_order=wo, event_type="LINESIDE_USED", source="web",
                                              payload={"part_no": part.part_no}, occurred_at=now)
                continue
            lot = Lot.objects.filter(part=part).order_by("received_at").first()
            sec, source = predict_travel_sec(part=part, now=now, queue_len=queue_length(now))
            task = SupplyTask.objects.create(
                work_order=wo,
                part=part,
                lot=lot,
                pickup=part.pickup_location,
                required_at=wo.planned_at - timedelta(minutes=REQUIRED_LEAD_MIN),
                predicted_travel_sec=sec,
                prediction_source=source,
            )
            EquipmentEvent.objects.create(
                work_order=wo, supply_task=task, event_type="SUPPLY_REQUESTED", source="web",
                payload={"part_no": part.part_no, "lot_no": lot.lot_no if lot else None}, occurred_at=now,
            )
            created.append(task)
    return created


def free_amrs():
    busy = set(SupplyTask.objects.filter(status__in=ACTIVE_STATUSES).values_list("amr_id", flat=True))
    return [a for a in settings.AMR_IDS if a not in busy]


def ranked_pending(now=None):
    pending = list(SupplyTask.objects.filter(status=SupplyTask.Status.PENDING).select_related("work_order", "part", "lot"))
    return sorted(pending, key=lambda t: priority_key(t, now))


@transaction.atomic
def dispatch_next(adapter, now=None):
    """빈 AMR마다 1순위 요청 1건씩만 RMF(또는 mock)로 보낸다."""
    now = now or timezone.now()
    sent = []
    for amr in free_amrs():
        queue = ranked_pending(now)
        if not queue:
            break
        task = queue[0]
        adapter.submit_delivery(task, amr, now)
        sent.append(task)
    return sent
