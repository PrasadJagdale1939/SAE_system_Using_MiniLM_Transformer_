import logging
from secrets import token_hex
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Account, Attempt, Classroom, Enrollment, Exam
from .exams import MAX_ANSWER_LENGTH, MAX_QUESTIONS, close_exam, exam_state, get_attempt, get_classroom, get_exam, total_awarded, total_marks
from .routes import ORIGIN
from .security import Db, now, teacher_account
from .semantic import MODEL_NAME, suggest_grades
from .views import redirect, render

router = APIRouter(prefix="/teacher", include_in_schema=False)
Teacher = Annotated[Account, Depends(teacher_account)]
logger = logging.getLogger(__name__)


def populate_suggestions(database: Session, exam: Exam, attempt: Attempt) -> bool:
    if attempt.suggestions:
        return True
    # The caller has committed the submission and released its exam lock.
    try:
        suggestions = suggest_grades(exam.questions, attempt.answers)
    except Exception:
        logger.exception("Model suggestions unavailable for attempt %s", attempt.id)
        return False
    attempt.suggestions = suggestions
    database.commit()
    return True


@router.get("/classrooms/new")
def new_classroom(request: Request, teacher: Teacher):
    return render(request, "classroom_form.html", account=teacher)


@router.post("/classrooms", dependencies=ORIGIN)
def create_classroom(
    database: Db, teacher: Teacher, name: Annotated[str, Form(min_length=1, max_length=120)],
    description: Annotated[str, Form(max_length=1000)] = "",
):
    if not name.strip():
        raise HTTPException(422, "Enter a classroom name.")
    classroom = Classroom(
        teacher_id=teacher.id, name=name.strip(), description=description.strip(), code=token_hex(5).upper(),
    )
    database.add(classroom)
    database.commit()
    return redirect(f"/teacher/classrooms/{classroom.id}")


@router.get("/classrooms/{classroom_id}")
def classroom_page(request: Request, database: Db, teacher: Teacher, classroom_id: int):
    classroom = get_classroom(database, classroom_id, teacher)
    exams = [
        (exam, exam_state(exam))
        for exam in database.scalars(
            select(Exam).where(Exam.classroom_id == classroom.id).order_by(Exam.id.desc())
        )
    ]
    roster = list(database.scalars(
        select(Account).join(Enrollment).where(Enrollment.classroom_id == classroom.id).order_by(Account.name)
    ))
    return render(request, "classroom.html", account=teacher, classroom=classroom, exams=exams, roster=roster)


@router.get("/classrooms/{classroom_id}/exams/new")
def new_exam(request: Request, database: Db, teacher: Teacher, classroom_id: int):
    classroom = get_classroom(database, classroom_id, teacher)
    return render(request, "exam_form.html", account=teacher, classroom=classroom, exam=None, limit=MAX_QUESTIONS)


@router.get("/exams/{exam_id}/edit")
def edit_exam(request: Request, database: Db, teacher: Teacher, exam_id: int):
    exam = get_exam(database, exam_id, teacher)
    if exam.state != "draft":
        raise HTTPException(409, "Only a draft exam can be edited.")
    classroom = get_classroom(database, exam.classroom_id, teacher)
    return render(request, "exam_form.html", account=teacher, classroom=classroom, exam=exam, limit=MAX_QUESTIONS)


@router.post("/classrooms/{classroom_id}/exams", dependencies=ORIGIN)
def save_exam(
    database: Db, teacher: Teacher, classroom_id: int,
    title: Annotated[str, Form(min_length=1, max_length=140)],
    duration: Annotated[int, Form(ge=1, le=240)],
    prompts: Annotated[list[str], Form(min_length=1, max_length=MAX_QUESTIONS)],
    references: Annotated[list[str], Form(min_length=1, max_length=MAX_QUESTIONS)],
    marks: Annotated[list[int], Form(min_length=1, max_length=MAX_QUESTIONS)],
    instructions: Annotated[str, Form(max_length=2000)] = "",
    exam_id: Annotated[int | None, Form()] = None,
):
    classroom = get_classroom(database, classroom_id, teacher)
    if not title.strip() or not len(prompts) == len(references) == len(marks):
        raise HTTPException(422, "Add a title and a question, reference answer, and marks for every row.")
    questions = []
    for prompt, reference, maximum in zip(prompts, references, marks, strict=True):
        prompt, reference = prompt.strip(), reference.strip()
        if not 1 <= len(prompt) <= MAX_ANSWER_LENGTH or not 1 <= len(reference) <= MAX_ANSWER_LENGTH or not 1 <= maximum <= 100:
            raise HTTPException(422, "Each question needs a prompt, a reference answer, and 1 to 100 marks.")
        questions.append({"prompt": prompt, "reference": reference, "marks": maximum})
    if exam_id is None:
        exam = Exam(classroom_id=classroom.id)
        database.add(exam)
    else:
        exam = get_exam(database, exam_id, teacher, change=True)
        if exam.state != "draft" or exam.classroom_id != classroom.id:
            raise HTTPException(409, "Only a draft exam can be edited.")
    exam.title = title.strip()
    exam.instructions = instructions.strip()
    exam.duration_minutes = duration
    exam.questions = questions
    database.commit()
    return redirect(f"/teacher/exams/{exam.id}")


@router.get("/exams/{exam_id}")
def teacher_exam(request: Request, database: Db, teacher: Teacher, exam_id: int):
    exam = get_exam(database, exam_id, teacher)
    classroom = database.get(Classroom, exam.classroom_id)
    attempts = database.execute(
        select(Attempt, Account.name).join(Account).where(Attempt.exam_id == exam.id).order_by(Account.name)
    ).all()
    return render(
        request, "teacher_exam.html", account=teacher, exam=exam, classroom=classroom,
        attempts=attempts, state=exam_state(exam), maximum=total_marks(exam),
        remaining=sum(attempt.reviewed_at is None for attempt, _ in attempts),
    )


@router.post("/exams/{exam_id}/state", dependencies=ORIGIN)
def change_state(database: Db, teacher: Teacher, exam_id: int, action: Annotated[str, Form()]):
    exam = get_exam(database, exam_id, teacher, change=True)
    if action == "open" and exam.state == "draft":
        exam.state = "open"
        exam.deadline = now() + exam.duration_minutes * 60
    elif action == "close" and exam.state == "open":
        close_exam(database, exam)
    elif action == "publish" and exam_state(exam) == "closed":
        close_exam(database, exam)
        attempts = list(database.scalars(select(Attempt).where(Attempt.exam_id == exam.id)))
        if not attempts or any(not attempt.reviewed_at for attempt in attempts):
            raise HTTPException(409, "Confirm every submitted exam before publishing marks.")
        exam.state = "published"
        exam.published_at = now()
    else:
        raise HTTPException(409, "This action is unavailable at the current exam stage.")
    database.commit()
    return redirect(f"/teacher/exams/{exam.id}")


@router.get("/exams/{exam_id}/attempts/{attempt_id}")
def review_page(
    request: Request, database: Db, teacher: Teacher, exam_id: int, attempt_id: int, model: str = "",
):
    exam = get_exam(database, exam_id, teacher)
    if exam_state(exam) not in {"closed", "published"}:
        raise HTTPException(409, "Review opens when the exam ends.")
    attempt = get_attempt(database, exam, attempt_id)
    student = database.get(Account, attempt.student_id)
    return render(
        request, "review.html", account=teacher, exam=exam, attempt=attempt, student=student,
        maximum=total_marks(exam), awarded=total_awarded(attempt),
        model_name=MODEL_NAME, model_failed=model == "unavailable",
    )


@router.post("/exams/{exam_id}/attempts/{attempt_id}/suggest", dependencies=ORIGIN)
def model_review(database: Db, teacher: Teacher, exam_id: int, attempt_id: int):
    exam = get_exam(database, exam_id, teacher, change=True)
    if exam_state(exam) != "closed":
        raise HTTPException(409, "Generate suggestions during review.")
    close_exam(database, exam)
    attempt = get_attempt(database, exam, attempt_id)
    database.commit()
    ok = populate_suggestions(database, exam, attempt)
    suffix = "" if ok else "?model=unavailable"
    return redirect(f"/teacher/exams/{exam.id}/attempts/{attempt.id}{suffix}")


@router.post("/exams/{exam_id}/attempts/{attempt_id}/review", dependencies=ORIGIN)
def save_review(
    database: Db, teacher: Teacher, exam_id: int, attempt_id: int,
    scores: Annotated[list[int], Form(min_length=1, max_length=MAX_QUESTIONS)],
    feedback: Annotated[list[str], Form(min_length=1, max_length=MAX_QUESTIONS)],
):
    exam = get_exam(database, exam_id, teacher, change=True)
    if exam_state(exam) != "closed":
        raise HTTPException(409, "Marks can be edited during the review stage.")
    close_exam(database, exam)
    attempt = get_attempt(database, exam, attempt_id)
    if not len(scores) == len(feedback) == len(exam.questions):
        raise HTTPException(422, "Enter marks for every question.")
    final = {}
    for index, (score, note, question) in enumerate(zip(scores, feedback, exam.questions, strict=True)):
        if not 0 <= score <= question["marks"] or len(note) > 1000:
            raise HTTPException(422, "Check that each mark is within its question limit and feedback fits.")
        final[str(index)] = {"score": score, "feedback": note.strip()}
    attempt.grades = final
    attempt.reviewed_at = now()
    database.commit()
    return redirect(f"/teacher/exams/{exam.id}")
