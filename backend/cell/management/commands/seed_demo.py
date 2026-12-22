"""시연 시나리오 데이터 생성 (합성 데이터): python manage.py seed_demo

[합성 데이터 생성·사용 방법 — 관통프로젝트 가이드 4.1]
- 무엇을: 부품 4종, 로트 8개, 작업지시 16건(V015~V030), 공급 작업·설비 이벤트, 체결 결과 연결
- 왜: MoRoOp(공급)과 PyScrew(체결)는 서로 다른 실험 데이터라, 둘을 '같은 차량'으로 잇는 작업지시·로트가
  실제로 존재하지 않는다. 시연 흐름(V024 · 로트 L017 추적, 품번 불일치 대기)을 보여주기 위해서만 만든다.
- 어떻게: 실행 시점 기준 상대 시각으로 만든다. 공급 요청의 예상 리드타임은 MoRoOp 학습 모델이 계산하고,
  체결 결과의 파형·토크·편차는 DB의 PyScrew 실측 체결 기록(ScrewRun)을 그대로 연결한다.
- 서비스의 주 데이터는 fixture(moroop_jobs 1,038건, pyscrew_runs 5,000건)이며 이 명령은 그것을 지우지 않는다.
"""

import math
import random
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Profile
from cell import screw, screw_ml
from cell.adapters import MockRmfAdapter, apply_event
from cell.models import (ActionNote, EquipmentEvent, FasteningResult, Lot, Part, ScrewRun, SupplyTask, WorkOrder)
from cell.services import generate_supply_requests

User = get_user_model()
PASSWORD = "ssafy1234!"


def demo_curve(final_torque, final_angle, bump=0.0, seed=0):
    """각도-토크 곡선 [[각도, 토크], ...]. bump>0이면 후반에 기준에서 벗어난 구간이 생긴다."""
    rnd = random.Random(seed)
    pts = []
    for i in range(0, 61):
        a = final_angle * i / 60
        x = i / 60
        t = final_torque * (x ** 2.2)
        if bump and 0.55 < x < 0.85:
            t += bump * math.sin((x - 0.55) / 0.30 * math.pi)
        pts.append([round(a, 1), round(t + rnd.uniform(-0.02, 0.02), 3)])
    return pts


# 재검토 시연에 쓸 PyScrew 불량 유형 (편차가 크고 체결기는 OK로 놓치기 쉬운 유형)
REVIEW_CLASSES = ["202_broken-contact-surface", "205_different-material"]


def real_run(stage, seq):
    """DB(PyScrew fixture)에서 실제 체결 1건을 고른다. 없으면 None(합성 곡선 사용)."""
    lib = screw.library()
    if not lib or not ScrewRun.objects.exists():
        return None
    thr = lib["review_threshold"]
    if stage == "review":
        qs = ScrewRun.objects.filter(condition="faulty", defect_class__in=REVIEW_CLASSES, max_deviation__gt=thr)
    else:
        qs = ScrewRun.objects.filter(defect_class="001_control-group", condition="normal", max_deviation__lte=thr)
    if screw_ml.load() is not None:
        flagged = screw_ml.flagged_ids(qs)
        qs = qs.filter(pk__in=flagged) if stage == "review" else qs.exclude(pk__in=flagged)
    qs = qs.order_by("id")
    n = qs.count()
    return qs[seq % n] if n else None


# 재체결까지 끝난 지난 차량. 유사 사례 조치 추천(F08)이 보여줄 '당시 조치'의 시연용 기록이다
PAST_CASES = [
    # (순서, 차종, 로트, 몇 분 전, PyScrew 불량 유형, 재검토 사유, 조치)
    (15, "A", "L011", -230, "205_different-material", "체결기는 OK였지만 곡선 후반 토크가 기준에서 벗어남. 부품 재질 확인 필요.",
     "부품 재질 라벨 확인 후 규격품으로 교체하고 재체결함. 같은 로트 잔량 격리."),
    (16, "B", "L015", -200, "202_broken-contact-surface", "착좌 구간에서 토크가 불안정함. 접촉면 확인 필요.",
     "접촉면 파손 확인. 도어 모듈 교체 후 재체결, 곡선 정상 범위 확인."),
    (17, "A", "L012", -170, "202_broken-contact-surface", "기준 곡선 대비 편차 큼. 체결 부위 육안 검사 요청.",
     "체결 부위 이물 제거, 나사 교체 후 재체결함."),
]


def add_past_cases(now, lots, author):
    """재체결 완료 차량과 당시 조치 기록을 만든다. PyScrew 실측이 없으면 비교할 파형이 없으므로 건너뛴다."""
    made = 0
    for seq, car, lot_no, minutes, defect, review, action in PAST_CASES:
        run = ScrewRun.objects.filter(condition="faulty", defect_class=defect).order_by("-max_deviation", "id")[seq % 3:][:1]
        if not run or WorkOrder.objects.filter(sequence=seq).exists():
            continue
        run = run[0]
        planned = now + timedelta(minutes=minutes)
        fastened = planned + timedelta(minutes=2)
        wo = WorkOrder.objects.create(code=f"WO-{seq:03d}", vehicle_no=f"V{seq:03d}", car_type=car, sequence=seq,
                                      planned_at=planned, status=WorkOrder.Status.FASTENED)
        n = len(run.curve)
        FasteningResult.objects.create(
            work_order=wo, lot=lots[lot_no], final_torque=run.final_torque, final_angle=run.total_angle,
            max_deviation=run.max_deviation, judgement=FasteningResult.Judgement.RETIGHTEN, screw_run=run,
            fastened_at=fastened, curve=[[round(run.total_angle * i / (n - 1), 1), t] for i, t in enumerate(run.curve)])
        for category, content, after in (("review", review, 3), ("action", action, 15)):
            note = ActionNote.objects.create(work_order=wo, author=author, category=category, content=content)
            ActionNote.objects.filter(pk=note.pk).update(created_at=fastened + timedelta(minutes=after))
        made += 1
    return made


class Command(BaseCommand):
    help = "LineSync 시연 데이터(V024 · 로트 L017 시나리오)를 새로 만든다."

    @transaction.atomic
    def handle(self, *args, **opts):
        # 시연 시나리오 데이터만 다시 만든다. 실데이터(MoRoOp·PyScrew)와 커뮤니티는 fixture로 따로 들어간다.
        for m in (ActionNote, EquipmentEvent, FasteningResult, SupplyTask, WorkOrder, Lot, Part):
            m.objects.all().delete()
        now = timezone.now()

        jh, _ = User.objects.get_or_create(username="jeonghun", defaults={"first_name": "김정훈"})
        bg, _ = User.objects.get_or_create(username="byeonggwan", defaults={"first_name": "김병관"})
        for u in (jh, bg):
            u.set_password(PASSWORD)
            u.save()
        Profile.objects.get_or_create(user=jh, defaults={"role": Profile.Role.PRODUCTION})
        Profile.objects.get_or_create(user=bg, defaults={"role": Profile.Role.QUALITY})

        parts = {
            "DM-A01": Part.objects.create(part_no="DM-A01", name="A차종 도어 모듈", car_type="A", pickup_location="창고-A1", lineside_qty=0),
            "DM-B01": Part.objects.create(part_no="DM-B01", name="B차종 도어 모듈", car_type="B", pickup_location="창고-B2", lineside_qty=0),
            "TR-A01": Part.objects.create(part_no="TR-A01", name="A차종 도어 트림", car_type="A", pickup_location="창고-A3", lineside_qty=20),
            "TR-B01": Part.objects.create(part_no="TR-B01", name="B차종 도어 트림", car_type="B", pickup_location="창고-B3", lineside_qty=20),
        }
        lots = {}
        lot_plan = [("L011", "DM-A01"), ("L012", "DM-A01"), ("L013", "DM-A01"), ("L014", "DM-A01"),
                    ("L015", "DM-B01"), ("L016", "DM-B01"), ("L017", "DM-B01"), ("L018", "DM-B01")]
        for i, (no, p) in enumerate(lot_plan):
            lots[no] = Lot.objects.create(lot_no=no, part=parts[p], quantity=10, received_at=now - timedelta(hours=10 - i))

        # 차량 투입 순서: V018~V023 완료/진행, V024 운반 중(B차종·L017), V025 품번 불일치, V026~V030 공급 요청
        plan = [
            ("V018", "A", -110, "done", "L011", 0.05), ("V019", "B", -95, "done", "L016", 0.08),
            ("V020", "B", -80, "done", "L017", 0.06), ("V021", "A", -65, "review", "L012", 1.35),
            ("V022", "B", -50, "review", "L017", 0.82), ("V023", "A", -35, "handed", "L013", None),
            ("V024", "B", 6, "transit", "L017", None), ("V025", "A", 2, "hold", "L018", None),
            ("V026", "B", 4, "req", None, None), ("V027", "A", 9, "req", None, None),
            ("V028", "A", 16, "req", None, None), ("V029", "B", 24, "req", None, None),
            ("V030", "A", 35, "req", None, None),
        ]
        # 시뮬레이션 연동(rmf)에서는 웹 mock이 운반 중으로 둔 차량을 관제가 이어받지 않아 영영 멈춰 있다.
        # 그래서 V023은 체결 완료로, V024는 배차 대기(로트 L017)로 두고 관제가 실제로 운반하게 한다.
        if settings.RMF_MODE == "rmf":
            plan = [(v, c, m, {"handed": "done", "transit": "waiting"}.get(s, s), l, d) for v, c, m, s, l, d in plan]
        mock = MockRmfAdapter()
        for seq, (veh, car, minutes, stage, lot_no, dev) in enumerate(plan, start=18):
            wo = WorkOrder.objects.create(code=f"WO-{seq:03d}", vehicle_no=veh, car_type=car, sequence=seq,
                                          planned_at=now + timedelta(minutes=minutes))
            if stage == "req":
                continue
            part = parts[f"DM-{car}01"]
            lot = lots[lot_no]
            t0 = wo.planned_at - timedelta(minutes=12)
            task = SupplyTask.objects.create(
                work_order=wo, part=part, lot=lot, pickup=part.pickup_location,
                required_at=wo.planned_at - timedelta(minutes=3), predicted_travel_sec=260 + seq % 4 * 25,
                prediction_source="fallback",
            )
            apply_event("SUPPLY_REQUESTED", task=task, source="web", occurred_at=t0 - timedelta(minutes=2),
                        payload={"part_no": part.part_no, "lot_no": lot.lot_no})
            if stage == "waiting":
                continue
            amr = "AMR-1" if seq % 2 == 0 else "AMR-2"
            if stage == "transit":
                # 지금 운반 중: 4분 전 출발, 교차로 대기 등으로 RMF가 예상 운반 9분을 보고 → 필요 시각을 넘김(지연 위험 시연)
                apply_event("DISPATCHED", task=task, amr_id="AMR-1", source="mock", occurred_at=now - timedelta(minutes=4),
                            payload={"pickup": task.pickup, "dropoff": task.dropoff, "expected_travel_sec": 540})
                continue
            mock.submit_delivery(task, amr, t0)
            apply_event("AMR_ARRIVED", task=task, source="mock", occurred_at=t0 + timedelta(seconds=task.predicted_travel_sec + 20))
            apply_event("HANDOVER_DONE", task=task, source="mock", occurred_at=t0 + timedelta(seconds=task.predicted_travel_sec + 70))
            if stage == "handed":
                continue
            # V025는 차종 A인데 B차종 로트(L018)가 실려 와서 여기서 '대기'로 바뀐다
            apply_event("AT_STATION", work_order=wo, source="mock", occurred_at=min(wo.planned_at, now))
            if stage == "hold":
                continue
            apply_event("FASTENED", work_order=wo, source="mock", occurred_at=wo.planned_at + timedelta(minutes=2))
            judgement = FasteningResult.Judgement.REVIEW if stage == "review" else FasteningResult.Judgement.OK
            real = real_run(stage, seq)
            if real:
                quality = screw_ml.assess_run(real)
                if quality is not None:
                    judgement = FasteningResult.Judgement.REVIEW if quality["flagged"] else FasteningResult.Judgement.OK
                # PyScrew 실제 체결 기록을 시연 차량에 연결 (공급·체결을 같은 차량으로 잇는 연결 자체는 시연용)
                n = len(real.curve)
                FasteningResult.objects.create(
                    work_order=wo, lot=lot, final_torque=real.final_torque, final_angle=real.total_angle,
                    max_deviation=real.max_deviation, judgement=judgement, screw_run=real,
                    fastened_at=wo.planned_at + timedelta(minutes=2),
                    curve=[[round(real.total_angle * i / (n - 1), 1), t] for i, t in enumerate(real.curve)],
                )
            else:
                final_torque = round(5.2 + (seq % 3) * 0.05 + (0.4 if stage == "review" else 0), 2)
                FasteningResult.objects.create(
                    work_order=wo, lot=lot, final_torque=final_torque, final_angle=720 + seq,
                    max_deviation=dev, judgement=judgement, fastened_at=wo.planned_at + timedelta(minutes=2),
                    curve=demo_curve(final_torque, 720 + seq, bump=dev if stage == "review" else 0, seed=seq),
                )
            if judgement == FasteningResult.Judgement.REVIEW:
                wo.status = WorkOrder.Status.REVIEW
                wo.save(update_fields=["status"])

        add_past_cases(now, lots, bg)
        v25 = WorkOrder.objects.get(vehicle_no="V025")

        # V026~ : 부품표·재고 기준 공급 요청 자동 생성 (트림은 공정 앞 재고로 충당)
        created = generate_supply_requests(now)

        ActionNote.objects.create(work_order=WorkOrder.objects.get(vehicle_no="V021"), author=bg, category="review",
                                  content="기준 곡선 대비 편차가 큼. 체결 부위와 나사 상태 확인 필요.")
        ActionNote.objects.create(work_order=v25, author=jh, category="memo", content="창고-B2 적재 위치 재확인 요청함.")

        self.stdout.write(self.style.SUCCESS(
            f"시연 데이터 생성 완료: 작업지시 {WorkOrder.objects.count()}건, 공급 요청 자동 생성 {len(created)}건. "
            f"로그인 jeonghun(생산 관리자), byeonggwan(품질 담당자) / {PASSWORD}"))
