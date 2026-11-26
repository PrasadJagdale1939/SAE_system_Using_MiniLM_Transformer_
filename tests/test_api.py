import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from sae_demo.app import app


class GradeApiTests(unittest.TestCase):
    client = TestClient(app)
    reference = "Plants use sunlight to make glucose. They release oxygen."

    def grade(self, student_answer: str, **overrides):
        return self.client.post(
            "/api/grade",
            json={
                "reference_answer": self.reference,
                "student_answer": student_answer,
                "max_score": 10,
                **overrides,
            },
        )

    def test_demo_docs_and_health(self):
        self.assertIn("Load example", self.client.get("/practice").text)
        self.assertEqual(self.client.get("/docs").status_code, 200)
        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"SAE_DATABASE_URL": f"sqlite:///{directory}/sae.sqlite3"}
        ):
            self.assertEqual(self.client.get("/health").json(), {"status": "ok"})

    def test_identical_answer_earns_full_marks(self):
        response = self.grade(self.reference)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "suggested_score": 10,
            "max_score": 10,
            "cosine_similarity": 1.0,
            "length_penalty_applied": False,
        })

    def test_blank_unrelated_and_empty_vocabulary_earn_zero(self):
        for answer in ("   ", "Mars orbits the Sun.", "???"):
            with self.subTest(answer=answer):
                self.assertEqual(self.grade(answer).json()["suggested_score"], 0)
        self.assertEqual(self.grade("!", reference_answer="?").json()["suggested_score"], 0)

    def test_short_answer_reports_penalty(self):
        result = self.grade("glucose").json()
        self.assertTrue(result["length_penalty_applied"])
        self.assertLess(result["suggested_score"], round(result["cosine_similarity"] * 10))

    def test_invalid_request_returns_validation_error(self):
        for overrides in ({"reference_answer": "   "}, {"max_score": 0}, {"max_score": 2.5}):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.grade(self.reference, **overrides).status_code, 422)
