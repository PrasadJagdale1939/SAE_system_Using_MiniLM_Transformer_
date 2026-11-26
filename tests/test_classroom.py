import os
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from sae_demo.app import app
from sae_demo.classroom.db import Account, Attempt, Classroom, Enrollment, Exam, engine, init_db
from sae_demo.classroom.security import now, passwords

ORIGIN = {"Origin": "http://testserver"}
PASSWORD = "example-classroom-password-1"
REFERENCE = "A primary key uniquely identifies each record in a database table."
ANSWER = "Each row in a relational table has a distinct identifier."


class ClassroomTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"SAE_DATABASE_URL": f"sqlite:///{directory}/test.sqlite3"}))
        init_db()
        self.addCleanup(engine().dispose)
        with Session(engine()) as database:
            password_hash = passwords.hash(PASSWORD)
            teacher = Account(name="Teacher", email="teacher@example.test", role="teacher", password_hash=password_hash)
            student = Account(name="Student", email="student@example.test", role="student", password_hash=password_hash)
            other = Account(name="Other teacher", email="other@example.test", role="teacher", password_hash=password_hash)
            database.add_all([teacher, student, other])
            database.flush()
            classroom = Classroom(teacher_id=teacher.id, name="Databases", description="", code="CLASS2026")
            database.add(classroom)
            database.flush()
            database.add(Enrollment(classroom_id=classroom.id, student_id=student.id))
            exam = Exam(classroom_id=classroom.id, title="SQL basics", duration_minutes=5, instructions="",
                       questions=[{"prompt": "What is a primary key?", "reference": REFERENCE, "marks": 5}])
            database.add(exam)
            database.flush()
            self.exam_id = exam.id
            database.commit()
        self.teacher = self.sign_in("teacher@example.test")
        self.student = self.sign_in("student@example.test")
        self.teacher_url = f"/teacher/exams/{self.exam_id}"
        self.student_url = f"/student/exams/{self.exam_id}"

    def sign_in(self, email):
        client = self.enterContext(TestClient(app, headers=ORIGIN, follow_redirects=False))
        response = client.post("/login", data={"email": email, "password": PASSWORD})
        self.assertEqual(response.status_code, 303)
        self.assertIn("httponly", response.headers["set-cookie"].lower())
        return client

    def open_exam(self):
        self.assertEqual(self.teacher.post(f"{self.teacher_url}/state", data={"action": "open"}).status_code, 303)
        self.assertEqual(self.student.post(f"{self.student_url}/start").status_code, 303)

    def test_enforces_roles_and_ownership(self):
        self.assertIn("Teacher dashboard", self.teacher.get("/dashboard").text)
        self.assertIn("Student dashboard", self.student.get("/dashboard").text)
        self.assertEqual(self.student.get(self.teacher_url).status_code, 403)
        self.assertEqual(self.teacher.get(self.student_url).status_code, 403)
        self.assertEqual(self.sign_in("other@example.test").get(self.teacher_url).status_code, 404)
        self.assertEqual(self.student.get(self.student_url).status_code, 404)
        response = self.teacher.post(
            f"{self.teacher_url}/state", data={"action": "open"}, headers={"Origin": "https://different.example"}
        )
        self.assertEqual(response.status_code, 403)

    def test_review_confirmation_and_publication_control_visibility(self):
        self.open_exam()
        self.assertNotIn(REFERENCE, self.student.get(self.student_url).text)
        with patch("sae_demo.classroom.teacher.suggest_grades", return_value={
            "0": {"score": 3, "similarity": 0.75, "note": "Review against the marking guide"}
        }):
            response = self.student.post(f"{self.student_url}/submit", data={"answers": [ANSWER], "revision": 0})
        self.assertEqual(response.status_code, 303)
        with Session(engine()) as database:
            attempt_id = database.scalar(select(Attempt.id).where(Attempt.exam_id == self.exam_id))
        review = f"{self.teacher_url}/attempts/{attempt_id}"
        self.assertEqual(self.teacher.get(review).status_code, 409)
        self.assertNotIn("Suggested", self.student.get(self.student_url).text)
        self.assertEqual(self.teacher.post(f"{self.teacher_url}/state", data={"action": "close"}).status_code, 303)
        self.assertIn("Suggested 3/5", self.teacher.get(review).text)
        self.assertEqual(self.teacher.post(f"{self.teacher_url}/state", data={"action": "publish"}).status_code, 409)
        self.assertEqual(self.teacher.post(f"{review}/review", data={"scores": [6], "feedback": [""]}).status_code, 422)
        response = self.teacher.post(f"{review}/review", data={"scores": [5], "feedback": ["Correct paraphrase."]})
        self.assertEqual(response.status_code, 303)
        self.assertNotIn("Correct paraphrase.", self.student.get(self.student_url).text)
        self.assertEqual(self.teacher.post(f"{self.teacher_url}/state", data={"action": "publish"}).status_code, 303)
        self.assertEqual(self.teacher.post(f"{review}/review", data={"scores": [2], "feedback": [""]}).status_code, 409)
        result = self.sign_in("student@example.test").get(self.student_url).text
        self.assertIn("Your published result", result)
        self.assertIn("Correct paraphrase.", result)
        self.assertIn(ANSWER, result)
        self.assertNotIn(REFERENCE, result)

    def test_expiry_keeps_last_saved_draft_and_rejects_late_edits(self):
        self.open_exam()
        draft = self.student.post(f"{self.student_url}/draft", json={"answers": [ANSWER], "revision": 0})
        self.assertEqual(draft.json(), {"revision": 1})
        stale = self.student.post(f"{self.student_url}/draft", json={"answers": ["stale"], "revision": 0})
        self.assertEqual(stale.status_code, 409)
        with Session(engine()) as database:
            database.get(Exam, self.exam_id).deadline = now() - 1
            database.commit()
        late = self.student.post(f"{self.student_url}/draft", json={"answers": ["late"], "revision": 1})
        self.assertEqual(late.status_code, 409)
        with Session(engine()) as database:
            attempt = database.scalar(select(Attempt).where(Attempt.exam_id == self.exam_id))
            self.assertEqual(attempt.answers, {"0": ANSWER})
            self.assertIsNotNone(attempt.submitted_at)
        self.assertIn("Your answers are saved", self.student.get(self.student_url).text)

    def test_model_failure_leaves_original_submission_available(self):
        self.open_exam()
        with patch("sae_demo.classroom.teacher.suggest_grades", side_effect=RuntimeError("model unavailable")):
            with self.assertLogs("sae_demo.classroom.teacher", level="ERROR"):
                response = self.student.post(f"{self.student_url}/submit", data={"answers": [ANSWER], "revision": 0})
        self.assertEqual(response.status_code, 303)
        with Session(engine()) as database:
            attempt = database.scalar(select(Attempt).where(Attempt.exam_id == self.exam_id))
            self.assertEqual(attempt.answers, {"0": ANSWER})
            self.assertIsNotNone(attempt.submitted_at)
            self.assertFalse(attempt.suggestions)

    def test_teacher_review_can_score_a_saved_answer_after_timeout(self):
        self.open_exam()
        self.assertEqual(
            self.student.post(f"{self.student_url}/draft", json={"answers": [ANSWER], "revision": 0}).status_code,
            200,
        )
        with Session(engine()) as database:
            database.get(Exam, self.exam_id).deadline = now() - 1
            attempt_id = database.scalar(select(Attempt.id).where(Attempt.exam_id == self.exam_id))
            database.commit()
        review = f"{self.teacher_url}/attempts/{attempt_id}"
        self.assertIn("review-suggestions.js", self.teacher.get(review).text)

        with patch("sae_demo.classroom.teacher.suggest_grades", side_effect=RuntimeError("model unavailable")):
            with self.assertLogs("sae_demo.classroom.teacher", level="ERROR"):
                failed = self.teacher.post(f"{review}/suggest")
        self.assertEqual(failed.headers["location"], f"{review}?model=unavailable")
        retry = self.teacher.get(failed.headers["location"]).text
        self.assertIn("Retry suggestions", retry)
        self.assertNotIn("review-suggestions.js", retry)

        with patch("sae_demo.classroom.teacher.suggest_grades", return_value={
            "0": {"score": 4, "similarity": 0.80, "note": "Review against the marking guide"}
        }) as model:
            response = self.teacher.post(f"{review}/suggest")
        self.assertEqual(response.headers["location"], review)
        self.assertEqual(model.call_args.args[1], {"0": ANSWER})
        self.assertIn("Suggested 4/5", self.teacher.get(review).text)
        self.assertNotIn("review-suggestions.js", self.teacher.get(review).text)
