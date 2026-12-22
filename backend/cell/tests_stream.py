from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient, APITestCase

User = get_user_model()
SDP = "v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\n"


class SimStreamTest(APITestCase):
    def setUp(self):
        cache.clear()
        self.viewer, self.other, self.bridge = APIClient(), APIClient(), APIClient()
        self.viewer.force_authenticate(User.objects.create_user("viewer", password="pw123456"))
        self.other.force_authenticate(User.objects.create_user("other", password="pw123456"))
        self.bridge.force_authenticate(User.objects.create_user("sim-bridge"))

    def go_live(self):
        return self.bridge.post("/api/sim/stream/", {"session": "s1"}, format="json")

    def test_offer_and_answer_are_exchanged(self):
        self.assertFalse(self.viewer.get("/api/sim/stream/").data["live"])
        self.go_live()
        self.assertEqual(self.viewer.get("/api/sim/stream/").data, {"live": True, "session": "s1"})
        offer_id = self.viewer.post("/api/sim/stream/offers/", {"sdp": SDP}, format="json").data["id"]
        self.assertEqual(self.go_live().data["offers"], [{"id": offer_id, "sdp": SDP}])
        self.assertEqual(self.go_live().data["offers"], [])          # 한 번만 넘긴다
        url = f"/api/sim/stream/offers/{offer_id}/"
        self.assertIsNone(self.viewer.get(url).data["answer"])
        self.assertEqual(self.bridge.post(url, {"sdp": SDP}, format="json").status_code, 204)
        self.assertEqual(self.viewer.get(url).data["answer"], SDP)
        self.assertEqual(self.other.get(url).status_code, 404)       # 남의 요청은 못 본다

    def test_only_bridge_can_send(self):
        self.assertEqual(self.viewer.post("/api/sim/stream/", {"session": "x"}, format="json").status_code, 403)
        self.go_live()
        offer_id = self.viewer.post("/api/sim/stream/offers/", {"sdp": SDP}, format="json").data["id"]
        res = self.viewer.post(f"/api/sim/stream/offers/{offer_id}/", {"sdp": SDP}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(APIClient().get("/api/sim/stream/").status_code, 401)

    def test_offer_needs_live_sender_and_valid_sdp(self):
        self.assertEqual(self.viewer.post("/api/sim/stream/offers/", {"sdp": SDP}, format="json").status_code, 409)
        self.go_live()
        self.assertEqual(self.viewer.post("/api/sim/stream/offers/", {"sdp": "x"}, format="json").status_code, 400)
        self.bridge.post("/api/sim/stream/", {"live": False}, format="json")
        self.assertFalse(self.viewer.get("/api/sim/stream/").data["live"])
