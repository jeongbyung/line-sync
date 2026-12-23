from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from cell import ai
from cell.adapters import MockRmfAdapter, apply_event
from cell.models import Handover, Lot, Part, SupplyTask, WorkOrder
from cell.services import dispatch_next, generate_supply_requests, risk_level, slack_sec


class ServiceTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.part_b = Part.objects.create(part_no="DM-B01", name="B 도어", car_type="B", lineside_qty=0)
        self.part_a = Part.objects.create(part_no="DM-A01", name="A 도어", car_type="A", lineside_qty=1)
        self.lot_b = Lot.objects.create(lot_no="L017", part=self.part_b, received_at=self.now)
        self.wo_b = WorkOrder.objects.create(code="WO-024", vehicle_no="V024", car_type="B", sequence=24,
                                             planned_at=self.now + timedelta(minutes=10))
        self.wo_a = WorkOrder.objects.create(code="WO-025", vehicle_no="V025", car_type="A", sequence=25,
                                             planned_at=self.now + timedelta(minutes=30))

    def test_generate_uses_lineside_stock_first(self):
        created = generate_supply_requests(self.now)
        self.assertEqual([t.work_order.vehicle_no for t in created], ["V024"])  # A는 공정 앞 재고로 충당
        self.part_a.refresh_from_db()
        self.assertEqual(self.part_a.lineside_qty, 0)

    def test_slack_and_risk(self):
        task = SupplyTask.objects.create(work_order=self.wo_b, part=self.part_b, pickup="창고",
                                         required_at=self.now + timedelta(minutes=5), predicted_travel_sec=600)
        self.assertAlmostEqual(slack_sec(task, self.now), -300, delta=1)
        self.assertEqual(risk_level(-300), "danger")
        self.assertEqual(risk_level(120), "warn")
        self.assertEqual(risk_level(900), "ok")

    def test_dispatch_sends_only_top_priority_per_free_amr(self):
        far = SupplyTask.objects.create(work_order=self.wo_a, part=self.part_b, pickup="창고",
                                        required_at=self.now + timedelta(minutes=60), predicted_travel_sec=200)
        near = SupplyTask.objects.create(work_order=self.wo_b, part=self.part_b, pickup="창고",
                                         required_at=self.now + timedelta(minutes=5), predicted_travel_sec=200)
        with self.settings(AMR_IDS=["AMR-1"]):
            sent = dispatch_next(MockRmfAdapter(), self.now)
        self.assertEqual(sent, [near])
        far.refresh_from_db()
        self.assertEqual(far.status, SupplyTask.Status.PENDING)

    def test_boost_overrides_slack_order(self):
        far = SupplyTask.objects.create(work_order=self.wo_a, part=self.part_b, pickup="창고", priority_boost=1,
                                        required_at=self.now + timedelta(minutes=60), predicted_travel_sec=200)
        SupplyTask.objects.create(work_order=self.wo_b, part=self.part_b, pickup="창고",
                                  required_at=self.now + timedelta(minutes=5), predicted_travel_sec=200)
        with self.settings(AMR_IDS=["AMR-1"]):
            sent = dispatch_next(MockRmfAdapter(), self.now)
        self.assertEqual(sent, [far])

    def test_mock_flow_and_part_mismatch_hold(self):
        lot_b_on_a = SupplyTask.objects.create(work_order=self.wo_a, part=self.part_a, lot=self.lot_b, pickup="창고",
                                               required_at=self.now, predicted_travel_sec=100)
        adapter = MockRmfAdapter()
        adapter.submit_delivery(lot_b_on_a, "AMR-1", self.now)
        adapter.advance(lot_b_on_a)
        adapter.advance(lot_b_on_a)
        self.wo_a.refresh_from_db()
        self.assertEqual(self.wo_a.status, WorkOrder.Status.HANDED_OVER)
        apply_event("AT_STATION", work_order=self.wo_a)
        self.wo_a.refresh_from_db()
        self.assertEqual(self.wo_a.status, WorkOrder.Status.HOLD)
        self.assertIn("L017", self.wo_a.hold_reason)


class AiReportTests(TestCase):
    fixtures = ["pyscrew_runs", "community"]

    def setUp(self):
        call_command("seed_demo")

    def test_validate_drops_items_with_unknown_refs(self):
        context = ai.build_context()
        raw = {
            "summary": "s",
            "supply_risks": [{"ref": ["ST-9999"], "issue": "가짜", "action": "x"},
                             {"ref": [context["supply_risks"][0]["id"]], "issue": "진짜", "action": "확인"}],
            "fastening_reviews": [], "holds": [], "next_shift_checklist": ["a"],
        }
        clean, dropped = ai.validate_report(raw, context)
        self.assertEqual(dropped, 1)
        self.assertEqual(clean["supply_risks"][0]["issue"], "진짜")

    def test_hold_item_may_cite_the_wrong_lot(self):
        context = ai.build_context()
        raw = {"holds": [{"ref": ["WO-025", "L018"], "issue": "i", "action": "a"}],
               "supply_risks": [{"ref": [s["id"], s["amr"]], "issue": "i", "action": "a"} for s in context["supply_risks"] if s["amr"]]}
        clean, dropped = ai.validate_report(raw, context)
        self.assertEqual((dropped, clean["holds"][0]["ref"]), (0, ["WO-025", "L018"]))
        self.assertEqual(ai.keep_holds(clean, context), 0)

    def test_missing_hold_is_put_back(self):
        fake = {"summary": "특이사항 없음", "holds": [{"ref": ["WO-025", "L999"], "issue": "i", "action": "a"}]}
        with mock.patch.object(ai, "call_gms", return_value=fake):
            out = ai.generate_report()
        self.assertEqual([h["ref"] for h in out["after"]["holds"]], [["WO-025"]])
        self.assertEqual((out["meta"]["dropped_items"], out["meta"]["added_holds"]), (1, 1))

    def test_fallback_when_gms_fails(self):
        with mock.patch.object(ai, "call_gms", side_effect=RuntimeError("down")):
            out = ai.generate_report()
        self.assertEqual(out["meta"]["source"], "fallback")
        self.assertTrue(out["after"]["holds"])
        self.assertIn("V025", out["before"])

    def test_gms_output_is_validated(self):
        context = ai.build_context()
        fake = {"summary": "요약", "supply_risks": [{"ref": [context["supply_risks"][0]["id"]], "issue": "i", "action": "a"}],
                "fastening_reviews": [{"ref": ["WO-999"], "issue": "환각", "action": "a"}], "holds": [],
                "next_shift_checklist": []}
        with mock.patch.object(ai, "call_gms", return_value=fake):
            out = ai.generate_report()
        self.assertEqual(out["meta"]["source"], "gms")
        self.assertEqual(out["meta"]["dropped_items"], 1)


@override_settings(RMF_MODE="mock")      # .env가 rmf여도 배차 버튼 테스트가 돌게
class ApiTests(TestCase):
    fixtures = ["moroop_jobs", "pyscrew_runs", "community"]

    def setUp(self):
        call_command("seed_demo")
        self.c = APIClient()
        token = self.c.post("/api/accounts/login/", {"username": "jeonghun", "password": "ssafy1234!"}, format="json").data["token"]
        self.c.credentials(HTTP_AUTHORIZATION="Token " + token)

    # ---- 데이터 (NF1303)
    def test_real_data_fixtures_loaded(self):
        from cell.models import KitSupplyJob, ScrewRun
        self.assertEqual(KitSupplyJob.objects.count(), 1038)
        self.assertEqual(ScrewRun.objects.count(), 5000)
        r = self.c.get("/api/kit-jobs/?late=true")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["count"], KitSupplyJob.objects.filter(late=True).count())
        self.assertLessEqual(len(r.data["results"]), 50)

    def test_kit_jobs_summary_shows_queue_effect(self):
        d = self.c.get("/api/kit-jobs/summary/").data
        q = {row["queue"]: row["late_rate"] for row in d["by_queue"]}
        self.assertLess(q["0"], q["1"])

    def test_screw_run_detail_and_similar(self):
        run = self.c.get("/api/screw-runs/?condition=faulty&flagged=true").data["results"][0]
        d = self.c.get(f"/api/screw-runs/{run['id']}/").data
        self.assertEqual(len(d["compare"]["similar"]), 3)
        self.assertNotIn(run["id"], [s["id"] for s in d["compare"]["similar"]])

    # ---- 인증·RESTful (F1304)
    def test_requires_login(self):
        self.assertEqual(APIClient().get("/api/dashboard/").status_code, 401)

    def test_method_not_allowed(self):
        self.assertEqual(self.c.delete("/api/dashboard/").status_code, 405)
        self.assertEqual(self.c.put("/api/dispatches/").status_code, 405)

    def test_signup(self):
        r = APIClient().post("/api/accounts/signup/", {"username": "newbie", "password": "abc12345", "role": "production"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertIn("token", r.data)

    def test_trace_lot_l017_finds_v024(self):
        r = self.c.get("/api/trace/?q=L017")
        self.assertEqual(r.data["type"], "lot")
        self.assertIn("V024", [row["vehicle_no"] for row in r.data["rows"]])

    def test_trace_finds_vehicles_known_only_from_fastening(self):
        """공급 기록 없이 체결 기록에만 로트가 남은 지난 차량도 로트·차량 양쪽에서 찾는다."""
        for lot, vehicle in (("L011", "V015"), ("L012", "V017"), ("L015", "V016")):
            self.assertIn(vehicle, [r["vehicle_no"] for r in self.c.get(f"/api/trace/?q={lot}").data["rows"]])
            self.assertEqual([r["lot_no"] for r in self.c.get(f"/api/trace/?q={vehicle}").data["rows"]], [lot])
        self.assertEqual(len([r for r in self.c.get("/api/trace/?q=L017").data["rows"] if r["vehicle_no"] == "V024"]), 1)

    def test_trace_vehicle_and_not_found(self):
        self.assertEqual(self.c.get("/api/trace/?q=v024").data["rows"][0]["lot_no"], "L017")
        self.assertEqual(self.c.get("/api/trace/?q=ZZZ").status_code, 404)

    # ---- 차량 투입 계획 등록 (F02)
    def test_register_work_order_then_generate_supply(self):
        planned = (timezone.now() + timedelta(minutes=20)).isoformat()
        res = self.c.post("/api/work-orders/", {"vehicle_no": "v101", "car_type": "B", "planned_at": planned}, format="json")
        self.assertEqual(res.status_code, 201)
        last = WorkOrder.objects.exclude(pk=res.data["id"]).order_by("-sequence").first()
        self.assertEqual(res.data["vehicle_no"], "V101")
        self.assertEqual(res.data["sequence"], last.sequence + 1)
        self.assertEqual(res.data["status"], "REQUESTED")
        self.assertTrue(res.data["code"].startswith("WO-"))
        created = self.c.post("/api/supply-tasks/").data
        self.assertIn(res.data["code"], [t["work_order"] for t in created])

    def test_register_work_order_validation(self):
        planned = (timezone.now() + timedelta(minutes=20)).isoformat()
        dup = WorkOrder.objects.first()
        res = self.c.post("/api/work-orders/", {"vehicle_no": dup.vehicle_no, "car_type": "A", "planned_at": planned}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("이미 등록된 차량", str(res.data["vehicle_no"]))
        res = self.c.post("/api/work-orders/", {"vehicle_no": dup.vehicle_no.lower(), "car_type": "A", "planned_at": planned}, format="json")
        self.assertEqual(res.status_code, 400)
        past = (timezone.now() - timedelta(hours=1)).isoformat()
        res = self.c.post("/api/work-orders/", {"vehicle_no": "V900", "car_type": "Z", "planned_at": past}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("car_type", res.data)
        self.assertIn("planned_at", res.data)

    # ---- 추천 (F1301)
    def test_dashboard_and_recommendations(self):
        d = self.c.get("/api/dashboard/").data
        self.assertEqual(d["holds"], 1)
        self.assertEqual(d["review_pending"], 2)
        self.assertTrue(d["next_checks"])
        slacks = [r["slack_sec"] for r in self.c.get("/api/recommendations/supply-risk/").data]
        self.assertEqual(slacks, sorted(slacks))

    def test_dashboard_amrs_mock_lists_fixed_ids(self):
        with override_settings(RMF_MODE="mock"):
            ids = [a["amr_id"] for a in self.c.get("/api/dashboard/").data["amrs"]]
        self.assertEqual(ids, ["AMR-1", "AMR-2"])

    def test_dashboard_amrs_rmf_lists_controller_amrs_in_transit(self):
        """rmf 모드: 관제(시뮬레이션)가 고른 AMR(AMR11 등)이 운반 중이면 그 AMR이 보인다."""
        task = SupplyTask.objects.filter(status=SupplyTask.Status.PENDING).first()
        apply_event("DISPATCHED", task=task, amr_id="AMR11", source="isaac", payload={"expected_travel_sec": 90})
        with override_settings(RMF_MODE="rmf"):
            amrs = self.c.get("/api/dashboard/").data["amrs"]
        busy = {a["amr_id"]: a for a in amrs}
        self.assertIn("AMR11", busy)
        self.assertEqual(busy["AMR11"]["task"], f"ST-{task.pk}")
        self.assertTrue(all(a["busy"] for a in amrs))

    def test_personalized_recommendation_uses_interest(self):
        # jeonghun은 fixture에서 DM-B01(B차종 도어 모듈)을 관심 부품으로 등록해 둠
        recs = self.c.get("/api/recommendations/?limit=10").data
        mine = [r for r in recs if r.get("personal")]
        self.assertTrue(mine)
        self.assertTrue(any("내 관심 부품" in reason for r in mine for reason in r["reasons"]))

    def test_interest_crud(self):
        r = self.c.post("/api/me/interests/", {"kind": "part", "value": "DM-A01"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.c.delete(f"/api/me/interests/{r.data['id']}/").status_code, 204)
        self.assertEqual(self.c.post("/api/me/interests/", {"kind": "x"}, format="json").status_code, 400)

    # ---- 공급·배차
    def test_boost_dispatch_events(self):
        pending = self.c.get("/api/supply-tasks/?status=PENDING&sort=slack").data
        last = pending[-1]
        r = self.c.patch(f"/api/supply-tasks/{last['id']}/", {"priority_boost": 1, "reason": "테스트"}, format="json")
        self.assertEqual(r.status_code, 200)
        sent = self.c.post("/api/dispatches/")
        self.assertEqual(sent.status_code, 201)
        self.assertEqual(sent.data["sent"][0]["task"], last["code"])
        self.assertEqual(self.c.post(f"/api/supply-tasks/{last['id']}/events/").status_code, 201)
        # 배차된 건은 우선순위 변경 불가
        self.assertEqual(self.c.patch(f"/api/supply-tasks/{last['id']}/", {"priority_boost": 2}, format="json").status_code, 409)

    def test_dispatch_conflict_when_no_free_amr(self):
        self.c.post("/api/dispatches/")
        self.c.post("/api/dispatches/")
        self.assertEqual(self.c.post("/api/dispatches/").status_code, 409)

    def test_bridge_event(self):
        task = SupplyTask.objects.get(work_order__vehicle_no="V024")
        r = self.c.post(f"/api/supply-tasks/{task.pk}/events/", {"event_type": "AMR_ARRIVED", "amr_id": "AMR-1"}, format="json")
        self.assertEqual(r.status_code, 201)
        task.refresh_from_db()
        self.assertEqual(task.status, SupplyTask.Status.ARRIVED)
        self.assertEqual(self.c.post(f"/api/supply-tasks/{task.pk}/events/", {"event_type": "BAD"}, format="json").status_code, 400)

    def test_similar_fastenings_recommend_past_actions(self):
        """F08: 비슷한 파형의 지난 차량과 당시 조치. 자기 자신과 체결 전 공급 조치는 나오지 않는다."""
        wo21 = WorkOrder.objects.get(code="WO-021")
        old = WorkOrder.objects.get(code="WO-022")
        note = old.notes.create(author=get_user_model().objects.first(), category="action", content="ST-9 우선순위 1로 조정")
        type(note).objects.filter(pk=note.pk).update(created_at=old.fastening.fastened_at - timedelta(minutes=30))
        cases = self.c.get("/api/work-orders/WO-021/similar-fastenings/").data["past_actions"]
        codes = [c["work_order"] for c in cases]
        self.assertEqual(sorted(codes), ["WO-015", "WO-016", "WO-017"])
        self.assertNotIn(wo21.code, codes)
        self.assertEqual([c["dtw"] for c in cases], sorted(c["dtw"] for c in cases))
        self.assertEqual([n["category_label"] for n in cases[0]["notes"]], ["재검토 사유", "조치"])

    def test_work_order_similar_fastenings(self):
        d = self.c.get("/api/work-orders/WO-021/similar-fastenings/").data
        self.assertGreater(d["max_deviation"], d["review_threshold"])
        self.assertEqual(len(d["similar"]), 3)

    # ---- 커뮤니티 (F1303)
    def test_handover_crud_comment_like(self):
        r = self.c.post("/api/handovers/", {"title": "야간 인계", "shift": "NIGHT", "memo": "m",
                                            "ai_report": {"summary": "s"}, "ai_meta": {"source": "fallback"}}, format="json")
        self.assertEqual(r.status_code, 201)
        hid = r.data["id"]
        c = self.c.post(f"/api/handovers/{hid}/comments/", {"content": "확인"}, format="json")
        self.assertEqual(c.status_code, 201)
        self.assertEqual(self.c.post(f"/api/handovers/{hid}/likes/").data["like_count"], 1)
        self.assertEqual(self.c.delete(f"/api/handovers/{hid}/likes/").data["like_count"], 0)
        self.assertEqual(self.c.delete(f"/api/handovers/{hid}/comments/{c.data['id']}/").status_code, 204)
        self.assertEqual(self.c.patch(f"/api/handovers/{hid}/", {"title": "수정"}, format="json").data["title"], "수정")
        self.assertEqual(self.c.delete(f"/api/handovers/{hid}/").status_code, 204)

    def test_cannot_delete_others_handover(self):
        others = Handover.objects.exclude(author__username="jeonghun").first()
        self.assertEqual(self.c.delete(f"/api/handovers/{others.pk}/").status_code, 403)

    def test_follow_and_following_feed(self):
        self.assertEqual(self.c.post("/api/users/night_lead/followers/").status_code, 201)
        feed = self.c.get("/api/handovers/?following=true").data
        self.assertIn("night_lead", {h["author"] for h in feed})
        self.assertEqual(self.c.delete("/api/users/night_lead/followers/").status_code, 204)
        self.assertEqual(self.c.post("/api/users/jeonghun/followers/").status_code, 400)

    # ---- 외부 API (F1302)
    def test_videos_without_key_returns_503(self):
        with self.settings(YOUTUBE_API_KEY=""):
            r = self.c.get("/api/videos/?topic=wheel")
        self.assertEqual(r.status_code, 503)
        self.assertIn("YOUTUBE_API_KEY", r.data["detail"])

    def test_videos_with_key(self):
        fake = mock.Mock(status_code=200)
        fake.json.return_value = {"items": [{"id": {"videoId": "abc"}, "snippet": {
            "title": "t", "channelTitle": "c", "thumbnails": {"default": {"url": "u"}}}}]}
        with self.settings(YOUTUBE_API_KEY="k"), mock.patch("cell.videos.requests.get", return_value=fake) as get, \
                mock.patch.dict("cell.videos._cache", clear=True):
            r = self.c.get("/api/videos/?topic=power")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(get.call_args.kwargs["params"]["q"], "inspecting battery disconnect switch")
        self.assertEqual(get.call_args.kwargs["params"]["videoEmbeddable"], "true")
        self.assertEqual(r.data["videos"][0]["url"], "https://www.youtube.com/watch?v=abc")

    def test_videos_unknown_topic_returns_400(self):
        self.assertEqual(self.c.get("/api/videos/?topic=screw").status_code, 400)


class SimMapTests(TestCase):
    """시뮬레이션 2D 지도: 브리지 계정만 보내고, 로그인한 사용자는 누구나 본다."""

    def setUp(self):
        from django.core.cache import cache
        from rest_framework.authtoken.models import Token
        cache.clear()
        User = get_user_model()
        self.bridge = APIClient()
        self.bridge.credentials(HTTP_AUTHORIZATION="Token " + Token.objects.create(user=User.objects.create(username="sim-bridge")).key)
        self.viewer = APIClient()
        self.viewer.credentials(HTTP_AUTHORIZATION="Token " + Token.objects.create(user=User.objects.create(username="viewer")).key)

    def test_layout_and_state_roundtrip(self):
        self.assertEqual(self.viewer.get("/api/sim/layout/").status_code, 404)
        self.assertFalse(self.viewer.get("/api/sim/state/").data["online"])
        lay = {"nodes": [{"id": "A", "x": 0, "y": 0, "kind": "lane"}, {"id": "B", "x": 3, "y": 0, "kind": "park"}],
               "links": [["A", "B", 1]], "cells": []}
        self.assertEqual(self.bridge.post("/api/sim/layout/", lay, format="json").status_code, 201)
        st = {"t": 12.3, "robots": [{"id": "AMR01", "x": 1.5, "y": 0, "yaw": 0, "phase": "TO_PICKUP"}], "cells": []}
        self.assertEqual(self.bridge.post("/api/sim/state/", st, format="json").status_code, 204)
        self.assertEqual(len(self.viewer.get("/api/sim/layout/").data["nodes"]), 2)
        got = self.viewer.get("/api/sim/state/").data
        self.assertTrue(got["online"])
        self.assertEqual(got["robots"][0]["id"], "AMR01")

    def test_only_bridge_can_post(self):
        st = {"robots": []}
        self.assertEqual(self.viewer.post("/api/sim/state/", st, format="json").status_code, 403)
        self.assertEqual(self.viewer.post("/api/sim/layout/", {"nodes": [], "links": []}, format="json").status_code, 403)
        self.assertEqual(APIClient().get("/api/sim/state/").status_code, 401)

    def test_rejects_bad_payload(self):
        self.assertEqual(self.bridge.post("/api/sim/layout/", {"nodes": "x"}, format="json").status_code, 400)
        self.assertEqual(self.bridge.post("/api/sim/state/", {"robots": "x"}, format="json").status_code, 400)
