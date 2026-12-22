from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from .models import (ActionNote, EquipmentEvent, FasteningResult, Handover, HandoverComment, Lot, SupplyTask,
                     WorkOrder)
from .services import expected_arrival, risk_level, slack_sec


class EventSerializer(serializers.ModelSerializer):
    supply_task = serializers.SerializerMethodField()

    class Meta:
        model = EquipmentEvent
        fields = ["id", "event_type", "source", "amr_id", "payload", "occurred_at", "supply_task"]

    def get_supply_task(self, obj):
        return f"ST-{obj.supply_task_id}" if obj.supply_task_id else None


class SupplyTaskSerializer(serializers.ModelSerializer):
    code = serializers.SerializerMethodField()
    work_order = serializers.CharField(source="work_order.code")
    vehicle_no = serializers.CharField(source="work_order.vehicle_no")
    car_type = serializers.CharField(source="work_order.car_type")
    part_no = serializers.CharField(source="part.part_no")
    part_name = serializers.CharField(source="part.name")
    lot_no = serializers.CharField(source="lot.lot_no", default=None)
    status_label = serializers.CharField(source="get_status_display")
    slack_sec = serializers.SerializerMethodField()
    risk = serializers.SerializerMethodField()
    expected_arrival = serializers.SerializerMethodField()

    class Meta:
        model = SupplyTask
        fields = [
            "id", "code", "work_order", "vehicle_no", "car_type", "part_no", "part_name", "lot_no", "pickup",
            "dropoff", "required_at", "predicted_travel_sec", "prediction_source", "amr_id", "status",
            "status_label", "priority_boost", "dispatched_at", "arrived_at", "handed_over_at", "slack_sec", "risk",
            "expected_arrival",
        ]

    def _now(self):
        return self.context.get("now") or timezone.now()

    def get_code(self, obj):
        return f"ST-{obj.pk}"

    def get_slack_sec(self, obj):
        return round(slack_sec(obj, self._now()))

    def get_risk(self, obj):
        if obj.status == SupplyTask.Status.HANDED_OVER:
            return "done"
        return risk_level(slack_sec(obj, self._now()))

    def get_expected_arrival(self, obj):
        return obj.arrived_at or expected_arrival(obj, self._now())


class SupplyTaskDetailSerializer(SupplyTaskSerializer):
    events = EventSerializer(many=True, read_only=True)

    class Meta(SupplyTaskSerializer.Meta):
        fields = SupplyTaskSerializer.Meta.fields + ["events"]


class FasteningSerializer(serializers.ModelSerializer):
    quality_ai = serializers.SerializerMethodField()

    def get_quality_ai(self, obj):
        from .screw_ml import assess_fastening
        return assess_fastening(obj) if obj.screw_run_id else None

    lot_no = serializers.CharField(source="lot.lot_no")
    judgement_label = serializers.CharField(source="get_judgement_display")

    class Meta:
        model = FasteningResult
        fields = ["final_torque", "final_angle", "max_deviation", "judgement", "judgement_label", "lot_no", "fastened_at", "quality_ai"]


class ActionNoteSerializer(serializers.ModelSerializer):
    author = serializers.CharField(source="author.username", read_only=True)
    category_label = serializers.CharField(source="get_category_display", read_only=True)

    class Meta:
        model = ActionNote
        fields = ["id", "category", "category_label", "content", "author", "created_at"]


class WorkOrderSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source="get_status_display")

    class Meta:
        model = WorkOrder
        fields = ["id", "code", "vehicle_no", "car_type", "sequence", "planned_at", "status", "status_label", "hold_reason"]


class WorkOrderCreateSerializer(serializers.ModelSerializer):
    """차량 투입 계획 등록 (F02). 작업지시 번호와 투입 순서는 비워 두면 다음 번호로 붙인다."""

    sequence = serializers.IntegerField(required=False, min_value=1)

    class Meta:
        model = WorkOrder
        fields = ["vehicle_no", "car_type", "sequence", "planned_at"]
        # 중복 검사는 아래 validate_*에서 (대문자로 맞춘 뒤, 한국어 문구로)
        extra_kwargs = {"vehicle_no": {"validators": []}}

    def validate_vehicle_no(self, value):
        value = value.strip().upper()
        if not value:
            raise serializers.ValidationError("차량 번호를 입력하세요.")
        if WorkOrder.objects.filter(vehicle_no=value).exists():
            raise serializers.ValidationError(f"{value}는 이미 등록된 차량입니다.")
        return value

    def validate_sequence(self, value):
        if WorkOrder.objects.filter(sequence=value).exists():
            raise serializers.ValidationError(f"투입 순서 {value}번은 이미 있습니다.")
        return value

    def validate_planned_at(self, value):
        if value < timezone.now() - timedelta(minutes=1):
            raise serializers.ValidationError("라인 도착 예정 시각은 지금 이후여야 합니다.")
        return value

    def create(self, data):
        last = WorkOrder.objects.order_by("-sequence").first()
        seq = data.get("sequence") or ((last.sequence + 1) if last else 1)
        nums = [int(c[3:]) for c in WorkOrder.objects.values_list("code", flat=True) if c[3:].isdigit()]
        code = f"WO-{(max(nums) + 1) if nums else 1:03d}"
        return WorkOrder.objects.create(code=code, sequence=seq, vehicle_no=data["vehicle_no"],
                                        car_type=data["car_type"], planned_at=data["planned_at"])


class WorkOrderDetailSerializer(WorkOrderSerializer):
    supply_tasks = SupplyTaskSerializer(many=True, read_only=True)
    events = EventSerializer(many=True, read_only=True)
    fastening = FasteningSerializer(read_only=True)
    notes = ActionNoteSerializer(many=True, read_only=True)

    class Meta(WorkOrderSerializer.Meta):
        fields = WorkOrderSerializer.Meta.fields + ["supply_tasks", "events", "fastening", "notes"]


class LotSerializer(serializers.ModelSerializer):
    part_no = serializers.CharField(source="part.part_no")
    part_name = serializers.CharField(source="part.name")
    car_type = serializers.CharField(source="part.car_type")

    class Meta:
        model = Lot
        fields = ["lot_no", "part_no", "part_name", "car_type", "quantity", "received_at"]


class HandoverCommentSerializer(serializers.ModelSerializer):
    author = serializers.CharField(source="author.username", read_only=True)

    class Meta:
        model = HandoverComment
        fields = ["id", "content", "author", "created_at"]

    def validate_content(self, v):
        if not v.strip():
            raise serializers.ValidationError("내용을 입력하세요.")
        return v


class HandoverSerializer(serializers.ModelSerializer):
    author = serializers.CharField(source="author.username", read_only=True)
    author_name = serializers.SerializerMethodField()
    shift_label = serializers.CharField(source="get_shift_display", read_only=True)
    comments = HandoverCommentSerializer(many=True, read_only=True)
    comment_count = serializers.IntegerField(source="comments.count", read_only=True)
    like_count = serializers.IntegerField(source="likes.count", read_only=True)
    liked = serializers.SerializerMethodField()

    class Meta:
        model = Handover
        fields = ["id", "author", "author_name", "shift", "shift_label", "title", "memo", "ai_report", "ai_meta",
                  "created_at", "comments", "comment_count", "like_count", "liked"]
        read_only_fields = ["ai_meta"]

    def get_author_name(self, obj):
        return obj.author.first_name or obj.author.username

    def get_liked(self, obj):
        req = self.context.get("request")
        return bool(req and req.user.is_authenticated and obj.likes.filter(pk=req.user.pk).exists())


# ---------- 실데이터 ----------
from .models import KitSupplyJob, ScrewRun  # noqa: E402


class KitSupplyJobSerializer(serializers.ModelSerializer):
    class Meta:
        model = KitSupplyJob
        fields = ["id", "job_id", "shift", "kit_id", "payload_qty", "released_at", "started_at", "finished_at",
                  "due_at", "queue_len", "lead_sec", "duration_sec", "late", "outcome"]


class ScrewRunSerializer(serializers.ModelSerializer):
    quality_ai = serializers.SerializerMethodField()

    def get_quality_ai(self, obj):
        from .screw_ml import assess_run
        return assess_run(obj)

    class_label = serializers.SerializerMethodField()

    class Meta:
        model = ScrewRun
        fields = ["id", "run_id", "defect_class", "class_label", "condition", "controller_result", "workpiece_id",
                  "final_torque", "total_angle", "max_deviation", "quality_ai"]

    def get_class_label(self, obj):
        from .screw import class_label
        return class_label(obj.defect_class)
