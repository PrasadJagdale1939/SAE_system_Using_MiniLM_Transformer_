from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Account, Attempt, Classroom, Enrollment, Exam, write_transaction
from .exams import MAX_ANSWER_LENGTH, MAX_QUESTIONS, close_exam, exam_state, get_exam, student_attempt, total_awarded, total_marks
from .routes import ORIGIN
from .security import Db, now, student_account
from .teacher import populate_suggestions
from .views import redirect, render

router = APIRouter(prefix="/student", include_in_schema=False)
Student = Annotated[Account, Depends(student_account)]
AnswerText = Annotated[str, StringConstraints(max_length=MAX_ANSWER_LENGTH)]


class Draft(BaseModel):
    answers: list[AnswerText] = Field(min_length=1, max_length=MAX_QUESTIONS)
    revision: int = Field(ge=0)


def store_answers(attempt: Attempt, exam: Exam, answers: list[str], revision: int) -> None:
    if attempt.revision != revision:
        raise HTTPException(409, "A newer version was saved. Reload the exam to see the saved answers.")
    if len(answers) != len(exam.questions) or any(len(answer) > MAX_ANSWER_LENGTH for answer in answers):
        raise HTTPException(422, "Keep each answer within the character limit.")
    attempt.answers = {str(index): answer.strip() for index, answer in enumerate(answers)}
    attempt.revision += 1


def finish_expired(database: Session, exam: Exam) -> None:
    if exam.state == "open" and exam_state(exam) == "closed":
        close_exam(database, exam)
        database.commit()


@router.post("/classrooms/join", dependencies=ORIGIN)
def join_classroom(
    database: Db, student: Student, code: Annotated[str, Form(max_length=16)],
):
    write_transaction(database)
    classroom = database.scalar(select(Classroom).where(Classroom.code == code.strip().upper()).with_for_update())
    if not classroom:
        raise HTTPException(404, "Classroom code not found. Confirm the code with your teacher.")
    if not database.get(Enrollment, (classroom.id, student.id)):
        database.add(Enrollment(classroom_id=classroom.id, student_id=student.id))
    database.commit()
    return redirect("/dashboard#classrooms")


@router.get("/exams/{exam_id}")
def student_exam(request: Request, database: Db, student: Student, exam_id: int):
    exam = get_exam(database, exam_id, student)
    attempt = student_attempt(database, exam, student)
    state = exam_state(exam)
    if state in {"closed", "published"} or (attempt and attempt.submitted_at):
        published = state == "published" and bool(attempt and attempt.reviewed_at)
        return render(
            request, "student_result.html", account=student, exam=exam, state=state, attempt=attempt,
            published=published, awarded=total_awarded(attempt) if published else None, maximum=total_marks(exam),
        )
    return render(
        request, "take_exam.html", account=student, exam=exam, attempt=attempt,
        maximum=total_marks(exam), server_now=now(), answer_limit=MAX_ANSWER_LENGTH,
    )


@router.post("/exams/{exam_id}/start", dependencies=ORIGIN)
def start_exam(database: Db, student: Student, exam_id: int):
    exam = get_exam(database, exam_id, student, change=True)
    if exam_state(exam) != "open":
        finish_expired(database, exam)
        return redirect(f"/student/exams/{exam.id}")
    if not student_attempt(database, exam, student):
        database.add(Attempt(exam_id=exam.id, student_id=student.id, started_at=now()))
    database.commit()
    return redirect(f"/student/exams/{exam.id}")


@router.post("/exams/{exam_id}/draft", dependencies=ORIGIN)
def save_draft(database: Db, student: Student, exam_id: int, draft: Draft):
    exam = get_exam(database, exam_id, student, change=True)
    attempt = student_attempt(database, exam, student)
    if not attempt:
        raise HTTPException(404, "Start the exam before saving answers.")
    if exam_state(exam) != "open" or attempt.submitted_at:
        finish_expired(database, exam)
        raise HTTPException(409, "This exam has ended or already been submitted.")
    store_answers(attempt, exam, draft.answers, draft.revision)
    database.commit()
    return {"revision": attempt.revision}


@router.post("/exams/{exam_id}/submit", dependencies=ORIGIN)
def submit_exam(
    database: Db, student: Student, exam_id: int,
    answers: Annotated[list[str], Form(min_length=1, max_length=MAX_QUESTIONS)],
    revision: Annotated[int, Form(ge=0)],
):
    exam = get_exam(database, exam_id, student, change=True)
    attempt = student_attempt(database, exam, student)
    if not attempt:
        raise HTTPException(404, "Start the exam before submitting answers.")
    if exam_state(exam) != "open":
        close_exam(database, exam)
    elif not attempt.submitted_at:
        store_answers(attempt, exam, answers, revision)
        attempt.submitted_at = now()
    # Also release the lock on repeated submissions before computing suggestions.
    database.commit()
    if attempt.submitted_at:
        populate_suggestions(database, exam, attempt)
    return redirect(f"/student/exams/{exam.id}")
