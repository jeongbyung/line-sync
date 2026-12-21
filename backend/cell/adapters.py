"""RMF 연동 인터페이스.

실제 연동(RmfBridgeAdapter)과 mock 구현(MockRmfAdapter)이 같은 이벤트 형식(apply_event)을 쓴다.
그래서 웹은 mock으로 개발하고, 시뮬레이션 PC에서는 RMF_MODE=rmf로 바꾸기만 하면 된다.
발표 중 시뮬레이션이 멈추면 RMF_MODE=mock으로 돌려 웹 흐름을 이어서 시연한다.
"""

from django.conf import settings
from django.utils import timezone

from .models import EquipmentEvent, SupplyTask, WorkOrder

# 공급 작업 이벤트 → (공급 작업 상태, 작업지시 상태)
EVENT_TRANSITIONS = {
    "DISPATCHED": (SupplyTask.Status.DISPATCHED, WorkOrder.Status.IN_TRANSIT),
    "AMR_ARRIVED": (SupplyTask.Status.ARRIVED, WorkOrder.Status.AMR_ARRIVED),
    "HANDOVER_DONE": (SupplyTask.Status.HANDED_OVER, WorkOrder.Status.HANDED_OVER),
}
# 작업지시 단계 이벤트
WORK_ORDER_EVENTS = {
    "AT_STATION": WorkOrder.Status.AT_STATION,
    "FASTENED": WorkOrder.Status.FASTENED,
}


def apply_event(event_type, *, task=None, work_order=None, amr_id="", source="mock", payload=None, occurred_at=None):
    """이벤트 1건을 기록하고 상태를 바꾼다. mock·RMF 브리지·외부 POST가 모두 이 함수를 쓴다."""
    occurred_at = occurred_at or timezone.now()
    payload = payload or {}
    if task is not None:
        work_order = task.work_order

    if event_type in EVENT_TRANSITIONS and task is not None:
        task_status, wo_status = EVENT_TRANSITIONS[event_type]
        task.status = task_status
        if event_type == "DISPATCHED":
            from .predictor import _load, exec_sec

            task.amr_id = amr_id or task.amr_id
            task.dispatched_at = occurred_at
            # 출발했으니 남은 시간은 대기 없이 운반 시간만. RMF가 예상 시간을 보내면 그 값을 쓴다
            if payload.get("expected_travel_sec"):
                task.predicted_travel_sec = float(payload["expected_travel_sec"])
                task.prediction_source = "rmf"
            else:
                task.predicted_travel_sec = exec_sec()
                task.prediction_source = "model" if _load() else "fallback"
        elif event_type == "AMR_ARRIVED":
            task.arrived_at = occurred_at
        elif event_type == "HANDOVER_DONE":
            task.handed_over_at = occurred_at
        task.save()
        # 작업지시는 모든 공급 작업이 그 단계에 도달했을 때만 다음 상태로 넘어간다
        if _all_tasks_reached(work_order, task_status):
            work_order.status = wo_status
            work_order.save(update_fields=["status"])

    elif event_type == "AT_STATION" and work_order is not None:
        mismatch = _part_mismatch(work_order)
        if mismatch:
            work_order.status = WorkOrder.Status.HOLD
            work_order.hold_reason = mismatch
            payload = {**payload, "hold_reason": mismatch}
        else:
            work_order.status = WorkOrder.Status.AT_STATION
        work_order.save(update_fields=["status", "hold_reason"])

    elif event_type in WORK_ORDER_EVENTS and work_order is not None:
        work_order.status = WORK_ORDER_EVENTS[event_type]
        work_order.save(update_fields=["status"])

    return EquipmentEvent.objects.create(
        work_order=work_order, supply_task=task, amr_id=amr_id or (task.amr_id if task else ""),
        event_type=event_type, source=source, payload=payload, occurred_at=occurred_at,
    )


STATUS_ORDER = [SupplyTask.Status.PENDING, SupplyTask.Status.DISPATCHED, SupplyTask.Status.ARRIVED, SupplyTask.Status.HANDED_OVER]


def _all_tasks_reached(work_order, status):
    level = STATUS_ORDER.index(status)
    tasks = work_order.supply_tasks.exclude(status=SupplyTask.Status.CANCELLED)
    return all(STATUS_ORDER.index(t.status) >= level for t in tasks)


def _part_mismatch(work_order):
    """차종과 공급된 로트의 품번이 맞는지 확인. 맞지 않으면 사유 문자열."""
    for t in work_order.supply_tasks.exclude(status=SupplyTask.Status.CANCELLED).select_related("lot__part"):
        if t.lot and t.lot.part.car_type != work_order.car_type:
            return f"{work_order.car_type}차종에 {t.lot.part.car_type}차종 품번 {t.lot.part.part_no}(로트 {t.lot.lot_no}) 공급"
    return ""


class BaseRmfAdapter:
    mode = "base"

    def submit_delivery(self, task, amr_id, now=None):
        raise NotImplementedError


class MockRmfAdapter(BaseRmfAdapter):
    """RMF 없이 배송 요청을 받아 이벤트를 흉내 낸다. advance()로 한 단계씩 진행."""

    mode = "mock"
    NEXT = {
        SupplyTask.Status.DISPATCHED: "AMR_ARRIVED",
        SupplyTask.Status.ARRIVED: "HANDOVER_DONE",
    }

    def submit_delivery(self, task, amr_id, now=None):
        return apply_event("DISPATCHED", task=task, amr_id=amr_id, source="mock",
                           payload={"pickup": task.pickup, "dropoff": task.dropoff}, occurred_at=now)

    def advance(self, task, now=None):
        event = self.NEXT.get(task.status)
        if not event:
            return None
        return apply_event(event, task=task, source="mock", occurred_at=now)


class RmfBridgeAdapter(BaseRmfAdapter):
    """시뮬레이션 PC의 관제 브리지로 배송 요청을 넘긴다 (김병관 담당).

    처음 계획(Open-RMF) 때 붙인 이름을 그대로 쓴다. 지금 시뮬레이션은 직접 구현한 다중 AMR 관제와
    Isaac Sim 디지털 트윈이다. 브리지는 sim-bridge 계정 토큰으로 AMR·설비 상태를 아래 주소로 돌려보내고,
    상태 변경은 apply_event가 처리한다.
      - 공급 작업: POST /api/supply-tasks/<id>/events/  (DISPATCHED, AMR_ARRIVED, HANDOVER_DONE)
      - 작업지시:  POST /api/work-orders/<code>/events/ (AT_STATION, FASTENED)
    """

    mode = "rmf"

    def submit_delivery(self, task, amr_id, now=None):
        raise NotImplementedError("RMF 브리지 연결은 시뮬레이션 PC에서 설정합니다. 지금은 RMF_MODE=mock을 쓰세요.")


def get_adapter():
    return RmfBridgeAdapter() if settings.RMF_MODE == "rmf" else MockRmfAdapter()
