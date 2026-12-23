"""AMR 고장 대응 관제.

웹은 시뮬레이션 PC에 접속하지 않는다. 시뮬레이션(브리지)이 고장을 등록하고, 관제자가 만든 조치를 가져가 실행한 뒤
결과를 돌려준다.

  시뮬 → 웹   POST  /incidents/                 고장 등록 (같은 sim_key를 다시 보내면 기존 것을 돌려준다)
  관제자      POST  /incidents/<id>/actions/    조치 요청 {kind: retry | dispatch}  (생산 관리자)
  시뮬 ← 웹   GET   /incident-actions/?status=PENDING
  시뮬 → 웹   PATCH /incident-actions/<id>/     실행 결과
  시뮬 → 웹   PATCH /incidents/<id>/            단계·정지 시간·복구
"""

import time

from django.core.cache import cache
from django.db import transaction
from django.db.models import Avg, Count, Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from accounts.roles import Role, require_role

from .models import AmrIncident, IncidentAction
from .sim_map import OFFLINE_SEC, STATE_KEY, _is_bridge

ACTIVE = AmrIncident.ACTIVE
BUSY = (IncidentAction.Status.PENDING, IncidentAction.Status.RUNNING)
STATE_LABEL = {"down": "정지", "retry": "원격 재시도 중", "called": "작업자 이동 중", "manual": "작업자가 정비 구역으로 빼는 중",
               "onsite": "작업자가 현장에서 바로잡는 중", "swap": "예비 AMR 투입 중",
               "repair": "정비 구역에서 수리 중", "rejoin": "통로 복귀 중", "done": "복구 완료"}
DEMO_KEY, DEMO_TTL = "sim_demo_faults", 30
DEMO_CODES = {"path": "주행 경로 이탈", "drive": "구동부 이상"}


def sim_online():
    data = cache.get(STATE_KEY)
    return bool(data) and time.time() - data["received_at"] <= OFFLINE_SEC


class IncidentActionSerializer(serializers.ModelSerializer):
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    requested_by = serializers.SerializerMethodField()
    sim_key = serializers.CharField(source="incident.sim_key", read_only=True)
    amr_id = serializers.CharField(source="incident.amr_id", read_only=True)

    class Meta:
        model = IncidentAction
        fields = ["id", "incident", "sim_key", "amr_id", "kind", "kind_label", "status", "status_label", "detail",
                  "requested_by", "created_at", "finished_at"]
        read_only_fields = ["incident", "kind", "created_at", "finished_at"]

    def get_requested_by(self, obj):
        u = obj.requested_by
        return (u.first_name or u.username) if u else ""


class IncidentSerializer(serializers.ModelSerializer):
    ref = serializers.SerializerMethodField()
    level_label = serializers.CharField(source="get_level_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    state_label = serializers.SerializerMethodField()
    actions = IncidentActionSerializer(many=True, read_only=True)

    class Meta:
        model = AmrIncident
        fields = ["id", "ref", "sim_key", "source", "line", "amr_id", "code", "title", "level", "level_label", "loaded",
                  "status", "status_label", "state", "state_label", "max_blocked", "response_sec", "stop_sec", "total_sec",
                  "resolution", "occurred_at", "resolved_at", "actions"]
        read_only_fields = ["occurred_at", "resolved_at"]
        extra_kwargs = {"sim_key": {"validators": []}}         # 같은 고장을 다시 보내는 것은 오류가 아니다

    def get_ref(self, obj):
        return f"IN-{obj.pk}"

    def get_state_label(self, obj):
        return STATE_LABEL.get(obj.state, obj.state)


def _bridge_only():
    return Response({"detail": "시뮬레이션 브리지 계정만 보낼 수 있습니다."}, status=status.HTTP_403_FORBIDDEN)


@api_view(["GET", "POST"])
def incidents(request):
    """GET: 고장 목록(?status=active | RESOLVED …, 최근 100건) / POST: 고장 등록 (브리지)."""
    if request.method == "POST":
        if not _is_bridge(request.user):
            return _bridge_only()
        old = AmrIncident.objects.filter(sim_key=request.data.get("sim_key") or "").first()
        if old:
            return Response(IncidentSerializer(old).data)
        ser = IncidentSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(ser.data, status=status.HTTP_201_CREATED)
    qs = AmrIncident.objects.prefetch_related("actions__requested_by", "actions__incident")
    st = request.query_params.get("status")
    if st == "active":
        qs = qs.filter(status__in=ACTIVE)
    elif st:
        qs = qs.filter(status=st)
    return Response(IncidentSerializer(qs[:100], many=True).data)


@api_view(["GET"])
def incident_summary(request):
    """복구가 끝난 고장의 평균. 원격과 현장을 나눠 본다."""
    done = AmrIncident.objects.filter(status=AmrIncident.Status.RESOLVED)
    stat = dict(count=Count("id"), stop_avg=Avg("stop_sec"), stop_max=Max("stop_sec"), response_avg=Avg("response_sec"))
    rows = done.values("resolution").annotate(**stat).order_by("-count")
    return Response({**done.aggregate(**stat, unattended=Count("id", filter=Q(response_sec__isnull=True))),
                     "active": AmrIncident.objects.filter(status__in=ACTIVE).count(), "by_resolution": list(rows)})


@api_view(["GET", "PATCH"])
def incident_detail(request, pk):
    inc = get_object_or_404(AmrIncident, pk=pk)
    if request.method == "PATCH":
        if not _is_bridge(request.user):
            return _bridge_only()
        ser = IncidentSerializer(inc, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        finished = ser.validated_data.get("status") in (AmrIncident.Status.RESOLVED, AmrIncident.Status.CLOSED)
        ser.save(**({"resolved_at": timezone.now()} if finished else {}))
        if finished:                                    # 끝난 고장에 남은 조치는 더 실행되지 않는다
            inc.actions.filter(status__in=BUSY).update(
                status=IncidentAction.Status.FAILED, detail="실행하기 전에 고장이 끝났습니다", finished_at=timezone.now())
    return Response(IncidentSerializer(inc).data)


@api_view(["POST"])
@require_role(Role.PRODUCTION, ["POST"])
def incident_actions(request, pk):
    """관제자의 조치 요청. 한 고장에는 한 번에 하나만."""
    kind = request.data.get("kind")
    if kind not in IncidentAction.Kind.values:
        return Response({"detail": "kind는 retry 또는 dispatch입니다."}, status=status.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        inc = get_object_or_404(AmrIncident.objects.select_for_update(), pk=pk)
        if inc.status not in ACTIVE:
            return Response({"detail": "이미 끝난 고장입니다."}, status=status.HTTP_409_CONFLICT)
        if inc.state != "down" or inc.actions.filter(status__in=BUSY).exists():
            return Response({"detail": "이미 조치가 진행 중입니다."}, status=status.HTTP_409_CONFLICT)
        if not sim_online():
            return Response({"detail": "시뮬레이션이 꺼져 있어 명령을 보낼 수 없습니다."}, status=status.HTTP_409_CONFLICT)
        act = IncidentAction.objects.create(incident=inc, kind=kind, requested_by=request.user)
    return Response(IncidentActionSerializer(act).data, status=status.HTTP_201_CREATED)


@api_view(["GET"])
def action_list(request):
    """시뮬레이션이 가져갈 조치 (?status=PENDING)."""
    qs = IncidentAction.objects.select_related("incident", "requested_by")
    if request.query_params.get("status"):
        qs = qs.filter(status=request.query_params["status"])
    return Response(IncidentActionSerializer(qs[:100], many=True).data)


@api_view(["PATCH"])
def action_detail(request, pk):
    """시뮬레이션이 조치 결과를 돌려준다."""
    if not _is_bridge(request.user):
        return _bridge_only()
    act = get_object_or_404(IncidentAction, pk=pk)
    ser = IncidentActionSerializer(act, data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    done = ser.validated_data.get("status") in (IncidentAction.Status.SUCCEEDED, IncidentAction.Status.FAILED)
    ser.save(**({"finished_at": timezone.now()} if done else {}))
    return Response(ser.data)


@api_view(["GET", "POST"])
@require_role(Role.PRODUCTION, ["POST"])
def demo_faults(request):
    """시연용 고장 요청. 잠깐만 필요한 값이라 캐시에 30초 두고, 시뮬레이션이 읽어 간다."""
    rows = [r for r in cache.get(DEMO_KEY, []) if time.time() - r["at"] < DEMO_TTL]
    if request.method == "GET":
        return Response(rows)
    code, line = request.data.get("code"), request.data.get("line")
    if code not in DEMO_CODES or not isinstance(line, int) or not 1 <= line <= 9:
        return Response({"detail": "code(path | drive)와 line(번호)이 필요합니다."}, status=status.HTTP_400_BAD_REQUEST)
    if not sim_online():
        return Response({"detail": "시뮬레이션이 꺼져 있습니다."}, status=status.HTTP_409_CONFLICT)
    row = {"id": time.time_ns(), "at": time.time(), "code": code, "line": line}
    cache.set(DEMO_KEY, [*rows, row], DEMO_TTL)
    return Response(row, status=status.HTTP_201_CREATED)
