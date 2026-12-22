"""AMR 고장 대응 관제 API: 권한, 한 번에 하나의 조치, 시뮬레이션과 주고받는 순서, 인계서 반영."""
import time
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import Profile

from . import ai
from .models import AmrIncident, IncidentAction
from .sim_map import STATE_KEY

User = get_user_model()
BODY = {"sim_key": "isaac-1-1", "source": "isaac", "line": 2, "amr_id": "AMR05", "code": "path", "title": "주행 경로 이탈",
        "level": "CRITICAL", "loaded": True}


class IncidentApiTest(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.bridge = User.objects.create_user("sim-bridge")
        self.manager = User.objects.create_user("pm", first_name="관리자")
        self.quality = User.objects.create_user("qa")
        Profile.objects.update_or_create(user=self.manager, defaults={"role": "production"})
        Profile.objects.update_or_create(user=self.quality, defaults={"role": "quality"})
        cache.set(STATE_KEY, {"robots": [], "received_at": time.time()}, 60)

    def as_(self, user, method, path, body=None):
        self.client.force_authenticate(user)
        return getattr(self.client, method)(f"/api{path}", body, format="json")

    def make(self, **kw):
        return self.as_(self.bridge, "post", "/incidents/", {**BODY, **kw}).data

    def test_only_bridge_reports_and_repeats_are_ignored(self):
        self.assertEqual(self.as_(self.manager, "post", "/incidents/", BODY).status_code, 403)
        first = self.as_(self.bridge, "post", "/incidents/", BODY)
        again = self.as_(self.bridge, "post", "/incidents/", BODY)
        self.assertEqual((first.status_code, again.status_code), (201, 200))
        self.assertEqual(first.data["id"], again.data["id"])
        self.assertEqual(first.data["level_label"], "원격 조치 가능")
        self.assertEqual(self.as_(self.bridge, "post", "/incidents/", {"sim_key": "x"}).status_code, 400)

    def test_retry_then_dispatch_round_trip(self):
        pk = self.make(code="drive", level="FATAL")["id"]
        self.assertEqual(self.as_(self.quality, "post", f"/incidents/{pk}/actions/", {"kind": "retry"}).status_code, 403)
        self.assertEqual(self.as_(self.manager, "post", f"/incidents/{pk}/actions/", {"kind": "boom"}).status_code, 400)
        act = self.as_(self.manager, "post", f"/incidents/{pk}/actions/", {"kind": "retry"})
        self.assertEqual(act.status_code, 201)
        self.assertEqual(self.as_(self.manager, "post", f"/incidents/{pk}/actions/", {"kind": "dispatch"}).status_code, 409)
        todo = self.as_(self.bridge, "get", "/incident-actions/?status=PENDING").data
        self.assertEqual([(t["sim_key"], t["kind"]) for t in todo], [("isaac-1-1", "retry")])
        self.assertEqual(self.as_(self.manager, "patch", f"/incident-actions/{act.data['id']}/", {"status": "FAILED"}).status_code, 403)
        self.as_(self.bridge, "patch", f"/incident-actions/{act.data['id']}/", {"status": "FAILED", "detail": "현장 확인 필요"})
        second = self.as_(self.manager, "post", f"/incidents/{pk}/actions/", {"kind": "dispatch"})
        self.assertEqual(second.status_code, 201)
        self.as_(self.bridge, "patch", f"/incident-actions/{second.data['id']}/", {"status": "SUCCEEDED"})
        done = self.as_(self.bridge, "patch", f"/incidents/{pk}/", {"status": "RESOLVED", "state": "done", "stop_sec": 71.0,
                        "response_sec": 9.0, "total_sec": 300.0, "resolution": "현장 정비", "max_blocked": 2}).data
        self.assertIsNotNone(done["resolved_at"])
        self.assertEqual([a["status"] for a in done["actions"]], ["FAILED", "SUCCEEDED"])
        self.assertEqual(done["actions"][0]["requested_by"], "관리자")
        self.assertEqual(self.as_(self.manager, "post", f"/incidents/{pk}/actions/", {"kind": "retry"}).status_code, 409)
        self.assertEqual(self.as_(self.manager, "get", "/incidents/?status=active").data, [])
        s = self.as_(self.manager, "get", "/incidents/summary/").data
        self.assertEqual((s["count"], s["stop_avg"], s["unattended"]), (1, 71.0, 0))

    def test_no_command_while_simulation_is_off(self):
        pk = self.make()["id"]
        cache.delete(STATE_KEY)
        self.assertEqual(self.as_(self.manager, "post", f"/incidents/{pk}/actions/", {"kind": "retry"}).status_code, 409)
        self.assertEqual(self.as_(self.manager, "post", "/sim/faults/", {"line": 1, "code": "path"}).status_code, 409)

    def test_leftover_action_is_closed_with_the_incident(self):
        pk = self.make()["id"]
        self.as_(self.manager, "post", f"/incidents/{pk}/actions/", {"kind": "retry"})
        self.as_(self.bridge, "patch", f"/incidents/{pk}/", {"status": "CLOSED"})
        self.assertEqual(IncidentAction.objects.get().status, "FAILED")

    def test_demo_fault_request(self):
        self.assertEqual(self.as_(self.quality, "post", "/sim/faults/", {"line": 1, "code": "path"}).status_code, 403)
        self.assertEqual(self.as_(self.manager, "post", "/sim/faults/", {"line": "1", "code": "path"}).status_code, 400)
        self.assertEqual(self.as_(self.manager, "post", "/sim/faults/", {"line": 2, "code": "drive"}).status_code, 201)
        rows = self.as_(self.bridge, "get", "/sim/faults/").data
        self.assertEqual([(r["line"], r["code"]) for r in rows], [(2, "drive")])

    def test_handover_report_includes_incidents(self):
        pk = self.make()["id"]
        old = self.make(sim_key="isaac-1-0", amr_id="AMR01")["id"]
        AmrIncident.objects.filter(pk=old).update(occurred_at=timezone.now() - timedelta(hours=9))
        ctx = ai.build_context()
        self.assertEqual([r["id"] for r in ctx["equipment_incidents"]], [f"IN-{pk}"])
        self.assertIn("AMR05 주행 경로 이탈", ai.rule_based_report(ctx))
        raw = {"summary": "s", "equipment_incidents": [{"ref": [f"IN-{pk}", "AMR05"], "issue": "a", "action": "b"},
                                                       {"ref": ["IN-999"], "issue": "a", "action": "b"}]}
        with patch.object(ai, "call_gms", return_value=raw):
            out = ai.generate_report()
        self.assertEqual([i["ref"][0] for i in out["after"]["equipment_incidents"]], [f"IN-{pk}"])
        self.assertEqual(out["meta"]["dropped_items"], 1)
        with patch.object(ai, "call_gms", side_effect=RuntimeError):
            self.assertEqual(len(ai.generate_report()["after"]["equipment_incidents"]), 1)
