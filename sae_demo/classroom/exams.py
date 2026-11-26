from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Account, Attempt, Classroom, Enrollment, Exam, write_transaction
from .security import now

MAX_QUESTIONS = 12
MAX_ANSWER_LENGTH = 1200


def exam_state(exam: Exam) -> str:
    if exam.state == "open" and exam.deadline <= now():
        return "closed"
    return exam.state


def total_marks(exam: Exam) -> int:
    return sum(question["marks"] for question in exam.questions)


def total_awarded(attempt: Attempt) -> int:
    return sum(item["score"] for item in attempt.grades.values())


def get_classroom(database: Session, classroom_id: int, teacher: Account) -> Classroom:
    classroom = database.scalar(
        select(Classroom).where(Classroom.id == classroom_id, Classroom.teacher_id == teacher.id)
    )
    if not classroom:
        raise HTTPException(404, "Classroom not found.")
    return classroom


def get_exam(database: Session, exam_id: int, account: Account, change: bool = False) -> Exam:
    query = select(Exam).join(Classroom).where(Exam.id == exam_id)
    if account.role == "teacher":
        query = query.where(Classroom.teacher_id == account.id)
    else:
        query = query.join(Enrollment, Enrollment.classroom_id == Classroom.id).where(
            Enrollment.student_id == account.id, Exam.state != "draft"
        )
    if change:
        write_transaction(database)
        query = query.with_for_update(of=Exam)
    exam = database.scalar(query)
    if not exam:
        raise HTTPException(404, "Exam not found.")
    return exam


def student_attempt(database: Session, exam: Exam, account: Account) -> Attempt | None:
    return database.scalar(select(Attempt).where(Attempt.exam_id == exam.id, Attempt.student_id == account.id))


def get_attempt(database: Session, exam: Exam, attempt_id: int) -> Attempt:
    attempt = database.scalar(select(Attempt).where(Attempt.id == attempt_id, Attempt.exam_id == exam.id))
    if not attempt or (not attempt.submitted_at and exam_state(exam) != "closed"):
        raise HTTPException(404, "Submission not found.")
    return attempt


def close_exam(database: Session, exam: Exam) -> None:
    if exam.state != "open":
        return
    exam.state = "closed"
    exam.closed_at = min(now(), exam.deadline)
    pending = database.scalars(
        select(Attempt).where(Attempt.exam_id == exam.id, Attempt.submitted_at.is_(None))
    )
    for attempt in pending:
        attempt.submitted_at = exam.closed_at
