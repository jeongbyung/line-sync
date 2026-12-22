"""시연 흐름에서 끊기던 곳: 새 차량의 체결 결과, 트림 재고 중복 차감, rmf 모드의 mock 배차."""

from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from cell.models import EquipmentEvent, FasteningResult, Part, SupplyTask, WorkOrder


class DemoFlowTests(TestCase):
    fixtures = ["pyscrew_runs", "community"]

    def seed(self, mode="mock"):
        with override_settings(RMF_MODE=mode):
            call_command("seed_demo", verbosity=0)
        self.c = APIClient()
        token = self.c.post("/api/accounts/login/", {"username": "jeonghun", "password": "ssafy1234!"}, format="json").data["token"]
        self.c.credentials(HTTP_AUTHORIZATION="Token " + token)

    def register(self, vehicle_no):
        planned = (timezone.now() + timedelta(minutes=20)).isoformat()
        code = self.c.post("/api/work-orders/", {"vehicle_no": vehicle_no, "car_type": "B", "planned_at": planned}, format="json").data["code"]
        self.c.post("/api/supply-tasks/")
        return WorkOrder.objects.get(code=code)

    def finish(self, wo):
        for ev in ("AT_STATION", "FASTENED"):
            r = self.c.post(f"/api/work-orders/{wo.code}/events/", {"event_type": ev, "source": "isaac"}, format="json")
            self.assertEqual(r.status_code, 201)
        wo.refresh_from_db()

    def test_new_vehicle_gets_fastening_result(self):
        self.seed()
        wo = self.register("V101")                      # 투입 순서 31 → 불량 조건 파형
        self.finish(wo)
        d = self.c.get(f"/api/work-orders/{wo.code}/").data
        self.assertIsNotNone(d["fastening"])
        self.assertEqual(d["fastening"]["quality_ai"]["flagged"], d["fastening"]["judgement"] == "REVIEW")
        self.assertEqual(wo.status, WorkOrder.Status.REVIEW if d["fastening"]["judgement"] == "REVIEW" else WorkOrder.Status.FASTENED)
        self.assertEqual(len(self.c.get(f"/api/work-orders/{wo.code}/similar-fastenings/").data["similar"]), 3)
        self.assertEqual(wo.fastening.lot, wo.supply_tasks.get().lot)

    def test_repeated_fastened_keeps_result_and_human_decision(self):
        self.seed()
        wo = self.register("V101")
        self.finish(wo)
        FasteningResult.objects.filter(work_order=wo).update(judgement="RETIGHTEN")
        self.finish(wo)
        self.assertEqual(FasteningResult.objects.filter(work_order=wo).count(), 1)
        self.assertEqual(wo.fastening.judgement, "RETIGHTEN")
        self.assertEqual(wo.status, WorkOrder.Status.FASTENED)

    def test_generate_twice_uses_lineside_stock_once(self):
        self.seed()
        wo = self.register("V101")
        stock = dict(Part.objects.values_list("part_no", "lineside_qty"))
        for _ in range(25):
            self.assertEqual(self.c.post("/api/supply-tasks/").data, [])
        self.assertEqual(dict(Part.objects.values_list("part_no", "lineside_qty")), stock)
        self.assertEqual(EquipmentEvent.objects.filter(work_order=wo, event_type="LINESIDE_USED").count(), 1)
        self.assertFalse(SupplyTask.objects.filter(part__part_no__startswith="TR").exists())

    def test_rmf_seed_leaves_no_mock_transport(self):
        self.seed("rmf")
        self.assertFalse(SupplyTask.objects.filter(status__in=["DISPATCHED", "ARRIVED"]).exists())
        v24 = SupplyTask.objects.get(work_order__vehicle_no="V024")
        self.assertEqual((v24.status, v24.lot.lot_no), ("PENDING", "L017"))

    def test_rmf_dashboard_hides_mock_dispatch(self):
        self.seed("mock")                               # V024를 mock이 배차해 둔 상태에서 rmf로 바꾼 경우
        with override_settings(RMF_MODE="rmf"):
            self.assertEqual(self.c.get("/api/dashboard/").data["amrs"], [])
