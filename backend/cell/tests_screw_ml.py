import json
from django.test import SimpleTestCase
from cell import screw_ml

class ScrewMLTests(SimpleTestCase):
    def test_model_and_heldout_metrics(self):
        model = screw_ml.load()
        self.assertIsNotNone(model)
        m = screw_ml.metrics()
        self.assertEqual(m["test"], 1000)
        self.assertGreater(m["test_ml"]["recall"], m["test_legacy"]["recall"])
        self.assertLessEqual(m["test_ml"]["fpr"], .05)
        self.assertEqual(m["test_ml"]["tp"] + m["test_ml"]["fn"], m["test_faulty"])

    def test_prediction_uses_only_measured_features(self):
        fixture = screw_ml.ARTIFACT.parents[2] / "cell" / "fixtures" / "pyscrew_runs.json"
        row = json.loads(fixture.read_text(encoding="utf8"))[0]["fields"]
        a = screw_ml.assess(row["curve"], row["final_torque"], row["total_angle"])
        self.assertEqual(a["source"], "ml")
        self.assertEqual(a["flagged"], a["score"] > a["threshold"])
        self.assertIsNone(screw_ml.assess([], 2, 30))
        self.assertIsNone(screw_ml.assess(row["curve"], 2, 0))
