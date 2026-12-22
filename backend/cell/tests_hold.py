from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from cell.models import EquipmentEvent, WorkOrder


class HoldGuardTest(TestCase):
    """품번 불일치로 대기(HOLD) 중인 작업지시에는 체결 완료 이벤트를 받지 않는다."""

    def setUp(self):
        user = get_user_model().objects.create_user("tester", password="linesync-test-1234")
        self.client = APIClient()
        self.client.force_authenticate(user)
        self.wo = WorkOrder.objects.create(
            code="WO-900", vehicle_no="V900", car_type="A", sequence=900,
            planned_at=timezone.now() + timedelta(minutes=5),
            status=WorkOrder.Status.HOLD, hold_reason="A차종에 B차종 품번 DM-B01(로트 L018) 공급",
        )

    def post_fastened(self):
        return self.client.post(f"/api/work-orders/{self.wo.code}/events/", {"event_type": "FASTENED"}, format="json")

    def test_fastened_rejected_while_hold(self):
        res = self.post_fastened()
        self.assertEqual(res.status_code, 409)
        self.wo.refresh_from_db()
        self.assertEqual(self.wo.status, WorkOrder.Status.HOLD)
        self.assertFalse(EquipmentEvent.objects.filter(work_order=self.wo, event_type="FASTENED").exists())

    def test_fastened_allowed_after_hold_cleared(self):
        self.wo.status = WorkOrder.Status.AT_STATION
        self.wo.hold_reason = ""
        self.wo.save()
        res = self.post_fastened()
        self.assertEqual(res.status_code, 201)
        self.wo.refresh_from_db()
        self.assertEqual(self.wo.status, WorkOrder.Status.FASTENED)
