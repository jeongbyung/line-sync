from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from accounts.models import Profile
from cell.models import Part, SupplyTask, WorkOrder

User = get_user_model()


class RoleTests(TestCase):
    """F01: 조회는 누구나, 바꾸는 기능은 역할별로."""

    def setUp(self):
        part = Part.objects.create(part_no="DM-A01", name="A 도어", car_type="A", pickup_location="창고-A1")
        self.wo = WorkOrder.objects.create(code="WO-001", vehicle_no="V001", car_type="A", sequence=1,
                                           planned_at=timezone.now() + timedelta(minutes=30))
        self.task = SupplyTask.objects.create(work_order=self.wo, part=part, pickup="창고-A1",
                                              required_at=self.wo.planned_at, predicted_travel_sec=200)

    def client_for(self, role=None, **extra):
        user = User.objects.create_user(username=f"u_{role}_{len(extra)}", password="x", **extra)
        if role:
            Profile.objects.create(user=user, role=role)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION="Token " + Token.objects.create(user=user).key)
        return c

    def production_calls(self, c):
        planned = (timezone.now() + timedelta(hours=1)).isoformat()
        n = WorkOrder.objects.count() + 1
        return [
            c.post("/api/work-orders/", {"vehicle_no": f"V9{n}", "car_type": "A", "planned_at": planned}, format="json"),
            c.post("/api/supply-tasks/"),
            c.patch(f"/api/supply-tasks/{self.task.pk}/", {"priority_boost": 1}, format="json"),
            c.post("/api/dispatches/"),
        ]

    def note(self, c, category):
        return c.post("/api/work-orders/WO-001/notes/", {"category": category, "content": "확인"}, format="json").status_code

    def test_production_manager(self):
        c = self.client_for("production")
        self.assertNotIn(403, [r.status_code for r in self.production_calls(c)])
        self.assertEqual([self.note(c, k) for k in ("action", "review", "memo")], [403, 403, 201])

    def test_quality_manager(self):
        c = self.client_for("quality")
        self.assertEqual([r.status_code for r in self.production_calls(c)], [403] * 4)
        self.assertEqual([self.note(c, k) for k in ("action", "review", "memo")], [201, 201, 201])
        self.assertEqual(c.get("/api/supply-tasks/").status_code, 200)

    def test_staff_can_do_both(self):
        c = self.client_for(is_staff=True)
        self.assertNotIn(403, [r.status_code for r in self.production_calls(c)])
        self.assertEqual(self.note(c, "action"), 201)

    def test_account_without_role_chooses_once(self):
        c = self.client_for()
        self.assertIn("프로필에서 역할", c.post("/api/dispatches/").data["detail"])
        self.assertEqual(c.patch("/api/accounts/me/", {"role": "boss"}, format="json").status_code, 400)
        self.assertEqual(c.patch("/api/accounts/me/", {"role": "production"}, format="json").data["can"], ["production"])
        self.assertEqual(c.patch("/api/accounts/me/", {"role": "quality"}, format="json").status_code, 409)

    def test_simulation_bridge_reports_without_role(self):
        c = self.client_for()
        r = c.post(f"/api/supply-tasks/{self.task.pk}/events/", {"event_type": "DISPATCHED", "amr_id": "AMR01",
                                                               "source": "isaac"}, format="json")
        self.assertEqual(r.status_code, 201)

    def test_signup_requires_role(self):
        body = {"username": "newbie", "password": "cell-pass-77", "display_name": "신입"}
        self.assertEqual(APIClient().post("/api/accounts/signup/", body, format="json").status_code, 400)
        self.assertFalse(User.objects.filter(username="newbie").exists())
        r = APIClient().post("/api/accounts/signup/", {**body, "role": "quality"}, format="json")
        self.assertEqual((r.status_code, r.data["user"]["role_label"]), (201, "품질 담당자"))
