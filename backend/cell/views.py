"""LineSync REST API (F1304 RESTful 원칙).

- URL은 자원(명사)과 관계를 나타낸다: /supply-tasks/{id}/events/, /handovers/{id}/likes/ …
- HTTP Method는 DB 변화와 맞춘다: 조회 GET, 생성 POST, 일부 수정 PATCH, 삭제 DELETE. 그 밖의 Method는 405.
- 상태 코드: 생성 201, 삭제 204, 입력 오류 400, 미로그인 401, 권한 없음 403, 없음 404, 처리 불가 상태 409,
  외부 API 미설정 503 / 외부 API 오류 502.
"""

import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from accounts.roles import Role, deny_unless, require_role, role_of

from . import ai, fastening, recommend, screw, screw_ml, videos
from .adapters import EVENT_TRANSITIONS, WORK_ORDER_EVENTS, MockRmfAdapter, apply_event, get_adapter
from .models import (ActionNote, FasteningResult, Follow, Handover, HandoverComment, Interest, KitSupplyJob, Lot,
                     ScrewRun, SupplyTask, WorkOrder)
from .predictor import _load as load_model
from .serializers import (ActionNoteSerializer, EventSerializer, HandoverCommentSerializer, HandoverSerializer,
                          KitSupplyJobSerializer, LotSerializer, ScrewRunSerializer, SupplyTaskDetailSerializer,
                          SupplyTaskSerializer, WorkOrderCreateSerializer, WorkOrderDetailSerializer,
                          WorkOrderSerializer)
from .services import ACTIVE_STATUSES, dispatch_next, free_amrs, generate_supply_requests, risk_level, slack_sec

User = get_user_model()
PAGE_SIZE = 50


def paginate(request, qs, serializer_cls):
    """?page=N (50개씩). 응답: {count, page, pages, results}."""
    try:
        page = max(1, int(request.query_params.get("page", 1)))
    except ValueError:
        page = 1
    count = qs.count()
    pages = max(1, -(-count // PAGE_SIZE))
    items = qs[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
    return Response({"count": count, "page": page, "pages": pages,
                     "results": serializer_cls(items, many=True, context={"request": request}).data})


# =============================================================== 대시보드
def _dispatched_by(task):
    return task.events.filter(event_type="DISPATCHED").order_by("-occurred_at", "-id").values_list("source", flat=True).first()


@api_view(["GET"])
def dashboard(request):
    now = timezone.now()
    open_tasks = list(SupplyTask.objects.filter(status__in=[SupplyTask.Status.PENDING, *ACTIVE_STATUSES]))
    risks = [risk_level(slack_sec(t, now)) for t in open_tasks]
    # mock: 웹이 배차하는 고정 AMR 목록. rmf: 관제(시뮬레이션)가 어떤 AMR을 쓸지 정하므로 지금 운반 중인 AMR만 보인다
    active = {}
    for t in (SupplyTask.objects.filter(status__in=ACTIVE_STATUSES).exclude(amr_id="")
              .select_related("work_order").order_by("dispatched_at")):
        # rmf 모드에서 웹 mock이 배차해 둔 건(시드 데이터 등)은 관제가 운반하지 않으므로 뺀다
        if settings.RMF_MODE == "rmf" and _dispatched_by(t) == "mock":
            continue
        active.setdefault(t.amr_id, t)
    ids = sorted(active) if settings.RMF_MODE == "rmf" else settings.AMR_IDS
    amrs = []
    for amr in ids:
        t = active.get(amr)
        amrs.append({"amr_id": amr, "busy": bool(t), "task": f"ST-{t.pk}" if t else None, "task_id": t.pk if t else None,
                     "vehicle_no": t.work_order.vehicle_no if t else None,
                     "status_label": t.get_status_display() if t else "대기"})
    return Response({
        "now": now,
        "rmf_mode": settings.RMF_MODE,
        "work_orders_in_progress": WorkOrder.objects.exclude(status=WorkOrder.Status.FASTENED).count(),
        "work_orders_done": WorkOrder.objects.filter(status=WorkOrder.Status.FASTENED).count(),
        "supply_danger": risks.count("danger"),
        "supply_warn": risks.count("warn"),
        "supply_open": len(open_tasks),
        "review_pending": FasteningResult.objects.filter(judgement=FasteningResult.Judgement.REVIEW).count(),
        "holds": WorkOrder.objects.filter(status=WorkOrder.Status.HOLD).count(),
        "amrs": amrs,
        "next_checks": recommend.next_checks(now, user=request.user),
        "data_counts": {"kit_jobs": KitSupplyJob.objects.count(), "screw_runs": ScrewRun.objects.count()},
    })


# =============================================================== 공급 작업
@api_view(["GET", "POST"])
@require_role(Role.PRODUCTION, ["POST"])
def supply_tasks(request):
    """GET: 목록(?status=open|PENDING…&risk=danger&sort=slack) / POST: 부품표·재고 기준 공급 요청 자동 생성."""
    if request.method == "POST":
        created = generate_supply_requests()
        data = SupplyTaskSerializer(created, many=True).data
        return Response(data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
    qs = SupplyTask.objects.select_related("work_order", "part", "lot")
    st = request.query_params.get("status")
    if st == "open":
        qs = qs.filter(status__in=[SupplyTask.Status.PENDING, *ACTIVE_STATUSES])
    elif st:
        qs = qs.filter(status=st)
    data = SupplyTaskSerializer(qs, many=True, context={"now": timezone.now()}).data
    if request.query_params.get("risk"):
        data = [d for d in data if d["risk"] == request.query_params["risk"]]
    if request.query_params.get("sort") == "slack":
        data = sorted(data, key=lambda d: d["slack_sec"])
    return Response(data)


@api_view(["GET", "PATCH"])
@require_role(Role.PRODUCTION, ["PATCH"])
def supply_task_detail(request, pk):
    """GET: 상세+타임라인 / PATCH {priority_boost, reason}: 우선순위 조치 (배차 대기 건만)."""
    task = get_object_or_404(SupplyTask.objects.select_related("work_order", "part", "lot"), pk=pk)
    if request.method == "PATCH":
        if task.status != SupplyTask.Status.PENDING:
            return Response({"detail": "배차 대기 중인 요청만 우선순위를 바꿀 수 있습니다."}, status=status.HTTP_409_CONFLICT)
        try:
            boost = int(request.data.get("priority_boost"))
        except (TypeError, ValueError):
            return Response({"detail": "priority_boost(정수)가 필요합니다."}, status=status.HTTP_400_BAD_REQUEST)
        task.priority_boost = max(0, boost)
        task.save(update_fields=["priority_boost"])
        reason = request.data.get("reason") or "지연 위험"
        ActionNote.objects.create(work_order=task.work_order, author=request.user, category="action",
                                  content=f"ST-{task.pk} 우선순위 {task.priority_boost}로 조정 ({reason})")
    return Response(SupplyTaskDetailSerializer(task).data)


@api_view(["GET", "POST"])
def supply_task_events(request, pk):
    """GET: 이벤트 목록 / POST {event_type?}: 이벤트 기록.
    event_type 없이 보내면 mock 모드에서 다음 단계(운반 중→AMR 도착→인계 완료)로 진행한다. RMF 브리지도 여기로 보낸다."""
    task = get_object_or_404(SupplyTask, pk=pk)
    if request.method == "GET":
        return Response(EventSerializer(task.events.all(), many=True).data)
    event_type = request.data.get("event_type")
    if not event_type:
        event = MockRmfAdapter().advance(task)
        if event is None:
            return Response({"detail": "더 진행할 단계가 없습니다."}, status=status.HTTP_409_CONFLICT)
        return Response(EventSerializer(event).data, status=status.HTTP_201_CREATED)
    if event_type not in EVENT_TRANSITIONS:
        return Response({"detail": f"공급 작업 이벤트는 {', '.join(EVENT_TRANSITIONS)} 중 하나입니다."},
                        status=status.HTTP_400_BAD_REQUEST)
    event = apply_event(event_type, task=task, amr_id=request.data.get("amr_id", ""),
                        source=request.data.get("source", "rmf"), payload=request.data.get("payload") or {})
    return Response(EventSerializer(event).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@require_role(Role.PRODUCTION, ["POST"])
def dispatches(request):
    """배차 실행: 비어 있는 AMR마다 1순위 요청 1건을 RMF(또는 mock)에 보낸다."""
    if not free_amrs():
        return Response({"detail": "비어 있는 AMR이 없습니다."}, status=status.HTTP_409_CONFLICT)
    if not SupplyTask.objects.filter(status=SupplyTask.Status.PENDING).exists():
        return Response({"detail": "배차 대기 중인 요청이 없습니다."}, status=status.HTTP_409_CONFLICT)
    try:
        sent = dispatch_next(get_adapter())
    except NotImplementedError as e:
        return Response({"detail": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response({"sent": [{"task": f"ST-{t.pk}", "id": t.pk, "amr_id": t.amr_id} for t in sent]},
                    status=status.HTTP_201_CREATED)


# =============================================================== 작업지시
@api_view(["GET", "POST"])
@require_role(Role.PRODUCTION, ["POST"])
def work_orders(request):
    """GET: 작업지시 목록(투입 순서) / POST {vehicle_no, car_type, planned_at, sequence?}: 차량 투입 계획 등록 (F02)."""
    if request.method == "POST":
        ser = WorkOrderCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return Response(WorkOrderSerializer(ser.save()).data, status=status.HTTP_201_CREATED)
    return Response(WorkOrderSerializer(WorkOrder.objects.all(), many=True).data)


@api_view(["GET"])
def work_order_detail(request, code):
    return Response(WorkOrderDetailSerializer(get_object_or_404(WorkOrder, code=code)).data)


@api_view(["POST"])
def work_order_events(request, code):
    """작업지시 단계 이벤트(AT_STATION, FASTENED). Isaac Sim·RMF 브리지가 호출한다."""
    wo = get_object_or_404(WorkOrder, code=code)
    event_type = request.data.get("event_type")
    if event_type not in ("AT_STATION", *WORK_ORDER_EVENTS):
        return Response({"detail": "event_type은 AT_STATION 또는 FASTENED입니다."}, status=status.HTTP_400_BAD_REQUEST)
    if event_type == "FASTENED" and wo.status == WorkOrder.Status.HOLD:
        # 품번 불일치로 대기 중인 차량은 체결하면 안 된다. 잘못 온 체결 완료 이벤트는 기록하지 않고 거부한다.
        return Response({"detail": f"대기(품번 불일치) 중인 작업지시는 체결 완료로 바꿀 수 없습니다. 사유: {wo.hold_reason}"},
                        status=status.HTTP_409_CONFLICT)
    event = apply_event(event_type, work_order=wo, source=request.data.get("source", "isaac"),
                        payload=request.data.get("payload") or {})
    if event_type == "FASTENED":
        fastening.record_result(wo, event.occurred_at)
    return Response(EventSerializer(event).data, status=status.HTTP_201_CREATED)


@api_view(["GET", "POST"])
def work_order_notes(request, code):
    wo = get_object_or_404(WorkOrder, code=code)
    if request.method == "GET":
        return Response(ActionNoteSerializer(wo.notes.all(), many=True).data)
    ser = ActionNoteSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    if ser.validated_data.get("category", "memo") != "memo":      # 메모는 누구나, 재검토 사유·조치는 품질 담당자
        denied = deny_unless(request.user, Role.QUALITY)
        if denied:
            return denied
    ser.save(work_order=wo, author=request.user)
    return Response(ser.data, status=status.HTTP_201_CREATED)


@api_view(["GET"])
def work_order_similar_fastenings(request, code):
    """현재 작업지시의 체결 파형 vs 기준 곡선 + DTW 유사 과거 불량 3건 + 비슷한 차량의 당시 조치 (F08)."""
    wo = get_object_or_404(WorkOrder, code=code)
    fast = getattr(wo, "fastening", None)
    if fast is None:
        return Response({"detail": "체결 결과가 없습니다."}, status=status.HTTP_404_NOT_FOUND)
    result = screw.compare(fast.curve, exclude_id=fast.screw_run_id)
    if result is None:
        return Response({"detail": "기준 곡선이 없습니다. ml/prepare_pyscrew.py를 실행하세요."},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE)
    result["screw_run_id"] = fast.screw_run_id
    result["quality_ai"] = screw_ml.assess_fastening(fast) if fast.screw_run_id else None
    result["past_actions"] = recommend.past_action_cases(wo)
    return Response(result)


# =============================================================== 실데이터: MoRoOp · PyScrew
@api_view(["GET"])
def kit_jobs(request):
    """MoRoOp 키트 공급 이력 (?shift=&late=true&min_queue=)."""
    qs = KitSupplyJob.objects.all()
    if request.query_params.get("shift"):
        qs = qs.filter(shift=request.query_params["shift"])
    if request.query_params.get("late") in ("true", "false"):
        qs = qs.filter(late=request.query_params["late"] == "true")
    if request.query_params.get("min_queue", "").isdigit():
        qs = qs.filter(queue_len__gte=int(request.query_params["min_queue"]))
    return paginate(request, qs, KitSupplyJobSerializer)


@api_view(["GET"])
def kit_jobs_summary(request):
    """교대별·대기열별 지연률과 리드타임 (예측 모델의 근거 화면)."""
    by_shift = list(KitSupplyJob.objects.values("shift").annotate(
        jobs=Count("id"), late=Count("id", filter=Q(late=True)), lead=Avg("lead_sec")).order_by("shift"))
    by_queue = []
    for q in range(0, 4):
        qs = KitSupplyJob.objects.filter(queue_len__gte=q) if q == 3 else KitSupplyJob.objects.filter(queue_len=q)
        n = qs.count()
        by_queue.append({"queue": f"{q}+" if q == 3 else str(q), "jobs": n,
                         "late_rate": round(qs.filter(late=True).count() / n, 3) if n else None,
                         "lead_avg": round(qs.aggregate(a=Avg("lead_sec"))["a"] or 0, 1)})
    metrics_path = settings.BASE_DIR / "ml" / "artifacts" / "metrics.json"
    return Response({
        "total": KitSupplyJob.objects.count(),
        "late_total": KitSupplyJob.objects.filter(late=True).count(),
        "by_shift": [{**r, "lead": round(r["lead"] or 0, 1)} for r in by_shift],
        "by_queue": by_queue,
        "model_loaded": load_model() is not None,
        "metrics": json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.exists() else None,
    })


@api_view(["GET"])
def defect_classes(request):
    rows = ScrewRun.objects.values("defect_class").annotate(
        runs=Count("id"), faulty=Count("id", filter=Q(condition="faulty")),
        controller_nok=Count("id", filter=Q(condition="faulty", controller_result="NOK"))).order_by("defect_class")
    thr = (screw.library() or {}).get("review_threshold")
    meta = screw_ml.metrics()
    heldout = {r["defect_class"]: r for r in (meta or {}).get("by_class", [])}
    out = []
    for r in rows:
        test = heldout.get(r["defect_class"], {})
        out.append({**r, "class_label": screw.class_label(r["defect_class"]),
                    "review_rate": test.get("ml_rate"), "legacy_rate": test.get("baseline_rate"),
                    "test_faulty": test.get("count"), "controller_nok_rate": test.get("controller_rate")})
    return Response({"review_threshold": thr, "classes": out, "ml_metrics": meta,
                     "model_available": screw_ml.load() is not None})


@api_view(["GET"])
def screw_runs(request):
    """PyScrew 체결 기록 (?defect_class=&condition=normal|faulty&flagged=true)."""
    qs = ScrewRun.objects.all()
    if request.query_params.get("defect_class"):
        qs = qs.filter(defect_class=request.query_params["defect_class"])
    if request.query_params.get("condition"):
        qs = qs.filter(condition=request.query_params["condition"])
    thr = (screw.library() or {}).get("review_threshold")
    if request.query_params.get("flagged") == "true":
        ids = screw_ml.flagged_ids(qs)
        qs = qs.filter(pk__in=ids) if ids is not None else qs.filter(max_deviation__gt=thr) if thr else qs.none()
    return paginate(request, qs, ScrewRunSerializer)


@api_view(["GET"])
def screw_run_detail(request, pk):
    run = get_object_or_404(ScrewRun, pk=pk)
    data = ScrewRunSerializer(run).data
    data["compare"] = screw.compare(run.curve, exclude_id=run.pk)
    return Response(data)


# =============================================================== 추천 (F1301)
@api_view(["GET"])
def recommendations(request):
    """로그인 사용자 기준 '다음 확인 작업' (관심 부품·불량 유형 가산)."""
    try:
        limit = int(request.query_params.get("limit", 5))
    except ValueError:
        limit = 5
    return Response(recommend.next_checks(limit=limit, user=request.user))


@api_view(["GET"])
def recommend_supply(request):
    return Response(recommend.supply_risk())


@api_view(["GET"])
def recommend_fastening(request):
    return Response(recommend.fastening_review())


@api_view(["GET", "POST"])
def my_interests(request):
    if request.method == "GET":
        return Response(list(request.user.interests.values("id", "kind", "value")))
    kind, value = request.data.get("kind"), (request.data.get("value") or "").strip()
    if kind not in dict(Interest.KINDS) or not value:
        return Response({"detail": "kind(part|defect)와 value가 필요합니다."}, status=status.HTTP_400_BAD_REQUEST)
    obj, created = Interest.objects.get_or_create(user=request.user, kind=kind, value=value)
    return Response({"id": obj.id, "kind": obj.kind, "value": obj.value},
                    status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@api_view(["DELETE"])
def my_interest_detail(request, pk):
    get_object_or_404(Interest, pk=pk, user=request.user).delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


# =============================================================== 외부 API: YouTube (F1302)
@api_view(["GET"])
def video_list(request):
    """AMR 고장 조치 영상. ?topic=wheel | sensor | power | all"""
    topic = videos.TOPICS.get(request.query_params.get("topic", "wheel"))
    if topic is None:
        return Response({"detail": f"topic은 {', '.join(videos.TOPICS)} 중 하나입니다."}, status=status.HTTP_400_BAD_REQUEST)
    query = topic["query"]
    try:
        return Response({"query": query, "videos": videos.search(query)})
    except videos.VideoError as e:
        return Response({"query": query, "detail": str(e)}, status=e.status)


# =============================================================== 로트·차량 추적
def _trace_rows(work_orders_, lot_filter=None):
    """공급 작업의 로트마다 한 행. 공급 기록 없이 체결 기록에만 로트가 남은 차량도 빠뜨리지 않는다."""
    rows = []
    for wo in work_orders_:
        fast = getattr(wo, "fastening", None)
        used = [(t.part, t.lot, t) for t in wo.supply_tasks.select_related("lot__part", "part")]
        if fast and fast.lot_id not in {lot.pk for _, lot, _ in used if lot}:
            used.append((fast.lot.part, fast.lot, None))
        for part, lot, t in used:
            if lot_filter and (not lot or lot.lot_no != lot_filter):
                continue
            rows.append({
                "work_order": wo.code, "vehicle_no": wo.vehicle_no, "car_type": wo.car_type,
                "status_label": wo.get_status_display(), "part_no": part.part_no, "part_name": part.name,
                "lot_no": lot.lot_no if lot else None, "amr_id": t.amr_id if t else "",
                "handed_over_at": t.handed_over_at if t else None,
                "fastened_at": fast.fastened_at if fast else None,
                "judgement": fast.get_judgement_display() if fast else None,
                "final_torque": fast.final_torque if fast else None,
            })
    return rows


@api_view(["GET"])
def trace(request):
    """?q=차량 번호(V024)·작업지시(WO-024)·로트 번호(L017) 검색."""
    q = (request.query_params.get("q") or "").strip().upper()
    if not q:
        return Response({"detail": "차량 번호 또는 로트 번호를 입력하세요."}, status=status.HTTP_400_BAD_REQUEST)
    lot = Lot.objects.filter(lot_no=q).select_related("part").first()
    if lot:
        wos = WorkOrder.objects.filter(Q(supply_tasks__lot=lot) | Q(fastening__lot=lot)).distinct()
        return Response({"type": "lot", "lot": LotSerializer(lot).data, "rows": _trace_rows(wos, lot_filter=lot.lot_no)})
    wo = WorkOrder.objects.filter(Q(vehicle_no=q) | Q(code=q)).first()
    if wo:
        return Response({"type": "vehicle", "work_order": WorkOrderSerializer(wo).data, "rows": _trace_rows([wo])})
    return Response({"detail": f"'{q}'에 해당하는 차량이나 로트가 없습니다."}, status=status.HTTP_404_NOT_FOUND)


# =============================================================== 커뮤니티: 교대 인계 (F1303)
@api_view(["GET", "POST"])
def handovers(request):
    """GET ?author=username&following=true / POST: 인계글 작성."""
    if request.method == "POST":
        ser = HandoverSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        ser.save(author=request.user, ai_meta=request.data.get("ai_meta") or {})
        return Response(ser.data, status=status.HTTP_201_CREATED)
    qs = Handover.objects.select_related("author").prefetch_related("comments", "likes")
    if request.query_params.get("author"):
        qs = qs.filter(author__username=request.query_params["author"])
    if request.query_params.get("following") == "true":
        qs = qs.filter(author__follower_set__follower=request.user)
    return Response(HandoverSerializer(qs, many=True, context={"request": request}).data)


@api_view(["GET", "PATCH", "DELETE"])
def handover_detail(request, pk):
    h = get_object_or_404(Handover, pk=pk)
    if request.method == "GET":
        return Response(HandoverSerializer(h, context={"request": request}).data)
    if h.author != request.user:
        return Response({"detail": "작성자만 수정·삭제할 수 있습니다."}, status=status.HTTP_403_FORBIDDEN)
    if request.method == "DELETE":
        h.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    ser = HandoverSerializer(h, data=request.data, partial=True, context={"request": request})
    ser.is_valid(raise_exception=True)
    ser.save()
    return Response(ser.data)


@api_view(["GET", "POST"])
def handover_comments(request, pk):
    h = get_object_or_404(Handover, pk=pk)
    if request.method == "GET":
        return Response(HandoverCommentSerializer(h.comments.all(), many=True).data)
    ser = HandoverCommentSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    ser.save(handover=h, author=request.user)
    return Response(ser.data, status=status.HTTP_201_CREATED)


@api_view(["DELETE"])
def handover_comment_detail(request, pk, comment_pk):
    c = get_object_or_404(HandoverComment, pk=comment_pk, handover_id=pk)
    if c.author != request.user:
        return Response({"detail": "작성자만 삭제할 수 있습니다."}, status=status.HTTP_403_FORBIDDEN)
    c.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST", "DELETE"])
def handover_likes(request, pk):
    """POST: 좋아요 / DELETE: 좋아요 취소."""
    h = get_object_or_404(Handover, pk=pk)
    if request.method == "POST":
        h.likes.add(request.user)
        return Response({"liked": True, "like_count": h.likes.count()}, status=status.HTTP_201_CREATED)
    h.likes.remove(request.user)
    return Response({"liked": False, "like_count": h.likes.count()}, status=status.HTTP_200_OK)


@api_view(["POST"])
def ai_reports(request):
    """AI 인계 리포트 생성 (저장하지 않음). AI 사용 전(규칙 나열)·사용 후(GMS)를 함께 돌려준다."""
    return Response(ai.generate_report(memo=request.data.get("memo", "")))


# =============================================================== 사용자 프로필·팔로우
def _profile(request, user):
    return {
        "username": user.username,
        "display_name": user.first_name or user.username,
        "role_label": Role(role_of(user)).label if role_of(user) else "",
        "followers": user.follower_set.count(),
        "following": user.following_set.count(),
        "is_following": Follow.objects.filter(follower=request.user, following=user).exists(),
        "is_me": request.user == user,
        "handover_count": user.handovers.count(),
        "interests": list(user.interests.values("kind", "value")),
    }


@api_view(["GET"])
def user_detail(request, username):
    return Response(_profile(request, get_object_or_404(User, username=username)))


@api_view(["POST", "DELETE"])
def user_followers(request, username):
    """POST: 이 사용자를 팔로우 / DELETE: 언팔로우."""
    target = get_object_or_404(User, username=username)
    if target == request.user:
        return Response({"detail": "자기 자신은 팔로우할 수 없습니다."}, status=status.HTTP_400_BAD_REQUEST)
    if request.method == "POST":
        Follow.objects.get_or_create(follower=request.user, following=target)
        return Response(_profile(request, target), status=status.HTTP_201_CREATED)
    Follow.objects.filter(follower=request.user, following=target).delete()
    return Response(status=status.HTTP_204_NO_CONTENT)
