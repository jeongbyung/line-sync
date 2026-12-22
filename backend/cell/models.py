"""LineSync 도메인 모델.

작업지시(WorkOrder)를 중심으로 공급 작업, 설비 이벤트, 체결 결과, 부품 로트, 조치 기록을 연결한다.
"""

from django.conf import settings
from django.db import models


class Part(models.Model):
    """차종별 부품(품번). lineside_qty는 공정 앞 재고."""

    CAR_TYPES = [("A", "A차종"), ("B", "B차종")]

    part_no = models.CharField("품번", max_length=30, unique=True)
    name = models.CharField("부품명", max_length=50)
    car_type = models.CharField("차종", max_length=1, choices=CAR_TYPES)
    pickup_location = models.CharField("픽업 위치", max_length=30, default="창고-A")
    lineside_qty = models.PositiveIntegerField("공정 앞 재고", default=0)

    def __str__(self):
        return f"{self.part_no} {self.name}"


class Lot(models.Model):
    lot_no = models.CharField("로트 번호", max_length=20, unique=True)
    part = models.ForeignKey(Part, on_delete=models.PROTECT, related_name="lots")
    quantity = models.PositiveIntegerField(default=10)
    received_at = models.DateTimeField()

    def __str__(self):
        return self.lot_no


class WorkOrder(models.Model):
    """차량 1대의 의장 셀 작업지시. 상태는 README 3장의 전이 순서를 따른다."""

    class Status(models.TextChoices):
        REQUESTED = "REQUESTED", "공급 요청"
        IN_TRANSIT = "IN_TRANSIT", "운반 중"
        AMR_ARRIVED = "AMR_ARRIVED", "AMR 도착"
        HANDED_OVER = "HANDED_OVER", "부품 인계 완료"
        AT_STATION = "AT_STATION", "체결 위치 도착"
        FASTENED = "FASTENED", "체결 완료"
        HOLD = "HOLD", "대기(품번 불일치)"
        REVIEW = "REVIEW", "체결 재검토"

    code = models.CharField("작업지시 번호", max_length=20, unique=True)
    vehicle_no = models.CharField("차량 번호", max_length=10, unique=True)
    car_type = models.CharField("차종", max_length=1, choices=Part.CAR_TYPES)
    sequence = models.PositiveIntegerField("투입 순서", unique=True)
    planned_at = models.DateTimeField("라인 도착 예정 시각")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.REQUESTED)
    hold_reason = models.CharField("대기 사유", max_length=100, blank=True)

    class Meta:
        ordering = ["sequence"]

    def __str__(self):
        return f"{self.code}({self.vehicle_no})"


class SupplyTask(models.Model):
    """AMR 공급 작업. Django가 우선순위를 정하고, AMR이 비면 1순위만 RMF로 보낸다."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "배차 대기"
        DISPATCHED = "DISPATCHED", "운반 중"
        ARRIVED = "ARRIVED", "AMR 도착"
        HANDED_OVER = "HANDED_OVER", "인계 완료"
        CANCELLED = "CANCELLED", "취소"

    work_order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name="supply_tasks")
    part = models.ForeignKey(Part, on_delete=models.PROTECT)
    lot = models.ForeignKey(Lot, on_delete=models.SET_NULL, null=True, blank=True)
    pickup = models.CharField("픽업 위치", max_length=30)
    dropoff = models.CharField("하역 위치", max_length=30, default="공정 앞 랙")
    required_at = models.DateTimeField("부품 필요 시각")
    predicted_travel_sec = models.FloatField("예상 운반 시간(초)", default=0)
    prediction_source = models.CharField("예측 출처", max_length=20, default="fallback")
    amr_id = models.CharField(max_length=10, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    priority_boost = models.IntegerField("수동 우선순위 가산", default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    arrived_at = models.DateTimeField(null=True, blank=True)
    handed_over_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["required_at"]

    def __str__(self):
        return f"ST-{self.pk} {self.work_order.vehicle_no} {self.part.part_no}"


class EquipmentEvent(models.Model):
    """설비 이벤트 로그. mock 어댑터와 RMF 브리지가 같은 형식으로 기록한다."""

    SOURCES = [("mock", "mock"), ("rmf", "Open-RMF"), ("isaac", "Isaac Sim"), ("web", "웹")]

    work_order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name="events", null=True, blank=True)
    supply_task = models.ForeignKey(SupplyTask, on_delete=models.CASCADE, related_name="events", null=True, blank=True)
    amr_id = models.CharField(max_length=10, blank=True)
    event_type = models.CharField(max_length=30)
    source = models.CharField(max_length=10, choices=SOURCES, default="mock")
    payload = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField()

    class Meta:
        ordering = ["occurred_at", "id"]


class AmrIncident(models.Model):
    """공급 AMR 고장 한 건. 시뮬레이션이 등록하고 갱신하며, 시간(초)은 모두 공장(시뮬레이션) 시간이다."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "조치 필요"
        ACTING = "ACTING", "조치 중"
        RESOLVED = "RESOLVED", "복구 완료"
        CLOSED = "CLOSED", "기록 종료"

    # AGV 통신 표준 VDA 5050의 errorLevel 가운데 '지금 작업을 이어 갈 수 없는' 두 등급
    LEVELS = [("CRITICAL", "원격 조치 가능"), ("FATAL", "현장 조치 필요")]
    ACTIVE = (Status.OPEN, Status.ACTING)

    sim_key = models.CharField("시뮬레이션 고장 번호", max_length=60, unique=True)
    source = models.CharField(max_length=10, default="isaac")
    line = models.PositiveSmallIntegerField("라인")
    amr_id = models.CharField(max_length=10)
    code = models.CharField("고장 종류", max_length=20)
    title = models.CharField("고장 이름", max_length=50)
    level = models.CharField("등급", max_length=10, choices=LEVELS)
    loaded = models.BooleanField("랙을 싣고 있었음", default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    state = models.CharField("시뮬레이션 단계", max_length=10, default="down")
    max_blocked = models.PositiveSmallIntegerField("가장 많이 막힌 AMR 수", default=0)
    response_sec = models.FloatField("첫 조치까지(초)", null=True, blank=True)
    stop_sec = models.FloatField("통로를 막은 시간(초)", null=True, blank=True)
    total_sec = models.FloatField("복귀까지(초)", null=True, blank=True)
    resolution = models.CharField("복구 방법", max_length=50, blank=True)
    occurred_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-occurred_at", "-id"]

    def __str__(self):
        return f"IN-{self.pk} {self.amr_id} {self.title}"


class IncidentAction(models.Model):
    """관제자가 내린 조치. 시뮬레이션이 PENDING을 가져가 실행하고 결과를 돌려준다."""

    class Kind(models.TextChoices):
        RETRY = "retry", "원격 재시도"
        DISPATCH = "dispatch", "배차 제외 + 현장 출동"

    class Status(models.TextChoices):
        PENDING = "PENDING", "전달 대기"
        RUNNING = "RUNNING", "실행 중"
        SUCCEEDED = "SUCCEEDED", "성공"
        FAILED = "FAILED", "실패"

    incident = models.ForeignKey(AmrIncident, on_delete=models.CASCADE, related_name="actions")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    detail = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]


class FasteningResult(models.Model):
    """체결 결과. 파형(curve)은 [[각도, 토크], ...] 형식."""

    class Judgement(models.TextChoices):
        OK = "OK", "정상"
        REVIEW = "REVIEW", "재검토 필요"
        RETIGHTEN = "RETIGHTEN", "재체결 완료"
        NG = "NG", "불량 확정"

    work_order = models.OneToOneField(WorkOrder, on_delete=models.CASCADE, related_name="fastening")
    lot = models.ForeignKey(Lot, on_delete=models.PROTECT, related_name="fastenings")
    final_torque = models.FloatField("최종 토크(Nm)")
    final_angle = models.FloatField("최종 각도(deg)")
    max_deviation = models.FloatField("기준 곡선 최대 편차")
    judgement = models.CharField(max_length=10, choices=Judgement.choices, default=Judgement.OK)
    curve = models.JSONField(default=list, blank=True)
    # 시연 차량에 연결한 PyScrew 실측 체결 (공급·체결을 같은 차량으로 잇는 연결 자체는 시연용)
    screw_run = models.ForeignKey("ScrewRun", on_delete=models.SET_NULL, null=True, blank=True)
    fastened_at = models.DateTimeField()


class ActionNote(models.Model):
    """작업지시별 조치·재검토 사유·메모 (댓글형)."""

    CATEGORIES = [("action", "조치"), ("review", "재검토 사유"), ("memo", "메모")]

    work_order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    category = models.CharField(max_length=10, choices=CATEGORIES, default="memo")
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class Handover(models.Model):
    """교대 인계서(커뮤니티 게시글). AI 리포트와 사용자가 쓴 메모를 함께 저장한다."""

    SHIFTS = [("DAY", "주간"), ("NIGHT", "야간")]

    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="handovers")
    shift = models.CharField(max_length=5, choices=SHIFTS, default="DAY")
    title = models.CharField(max_length=100)
    memo = models.TextField("작성자 메모", blank=True)
    ai_report = models.JSONField("AI 인계 리포트", null=True, blank=True)
    ai_meta = models.JSONField("AI 생성 정보", default=dict, blank=True)
    likes = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="liked_handovers", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class HandoverComment(models.Model):
    handover = models.ForeignKey(Handover, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


# ---------------------------------------------------------------------------
# 외부 실데이터 (fixture로 제공, NF1303)
# ---------------------------------------------------------------------------
class KitSupplyJob(models.Model):
    """MoRoOp v1.1.0 키트 공급 job 1건 (KTH IPU Lab AMR 실측, CC BY 4.0).

    공급 리드타임 예측 모델의 학습 데이터이자, '공급 이력' 화면의 데이터다.
    """

    job_id = models.CharField(max_length=40, unique=True)
    shift = models.CharField("교대", max_length=24, db_index=True)
    kit_id = models.CharField(max_length=8)
    payload_qty = models.PositiveIntegerField("키트 구성품 수량")
    released_at = models.DateTimeField("요청 시각")
    started_at = models.DateTimeField("출발 시각")
    finished_at = models.DateTimeField("완료 시각")
    due_at = models.DateTimeField("납기")
    queue_len = models.PositiveIntegerField("요청 시점 대기열")
    lead_sec = models.FloatField("요청→완료(초)")
    duration_sec = models.FloatField("출발→완료(초)")
    late = models.BooleanField("납기 지연")
    outcome = models.CharField(max_length=12)

    class Meta:
        ordering = ["released_at"]


class ScrewRun(models.Model):
    """PyScrew s04 체결 1건 (TU Dortmund 실측, CC BY 4.0).

    curve는 회전각을 0~1로 정규화해 100점으로 다시 샘플링한 토크(Nm) 배열이다.
    """

    run_id = models.CharField(max_length=80, unique=True)
    defect_class = models.CharField("조건(불량 유형)", max_length=60, db_index=True)
    condition = models.CharField("정상/불량", max_length=10)
    controller_result = models.CharField("체결기 판정", max_length=4)
    workpiece_id = models.CharField(max_length=20)
    final_torque = models.FloatField("최종 체결 토크(Nm)")
    total_angle = models.FloatField("총 회전각(deg)")
    max_deviation = models.FloatField("기준 곡선 최대 편차(Nm)")
    curve = models.JSONField()

    class Meta:
        ordering = ["defect_class", "id"]


# ---------------------------------------------------------------------------
# 사용자 관계: 관심 항목(개인화 추천), 좋아요, 팔로우
# ---------------------------------------------------------------------------
class Interest(models.Model):
    """사용자가 담당·관심으로 등록한 부품 또는 불량 유형. 개인화 추천에 쓴다."""

    KINDS = [("part", "부품"), ("defect", "불량 유형")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="interests")
    kind = models.CharField(max_length=10, choices=KINDS)
    value = models.CharField(max_length=60)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "kind", "value")]


class Follow(models.Model):
    follower = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="following_set")
    following = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="follower_set")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("follower", "following")]
