import re
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from .db import Account, Attempt, Classroom, Enrollment, Exam, LoginSession, write_transaction
from .exams import exam_state
from .security import (
    COOKIE,
    DUMMY_PASSWORD_HASH,
    Db,
    authenticate,
    check_password,
    current_account,
    hash_token,
    now,
    passwords,
    same_origin,
    start_session,
)
from .views import redirect, render

router = APIRouter()
Email = Annotated[str, Form(max_length=254)]
Password = Annotated[str, Form(max_length=128)]
Current = Annotated[Account, Depends(current_account)]
EMAIL_PATTERN = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
ORIGIN = [Depends(same_origin)]


@router.get("/", include_in_schema=False)
def home():
    return redirect("/dashboard")


@router.get("/login", include_in_schema=False)
def login_page(request: Request, database: Db):
    if authenticate(request, database):
        return redirect("/dashboard")
    return render(request, "auth.html")


@router.post("/login", dependencies=ORIGIN, include_in_schema=False)
def login(request: Request, database: Db, email: Email, password: Password):
    email = email.strip().lower()
    write_transaction(database)
    account = database.scalar(select(Account).where(Account.email == email).with_for_update())
    if account and account.login_locked_until > now():
        return render(request, "auth.html", 429, error="Too many attempts. Try again in a few minutes.", email=email)
    if not check_password(password, account.password_hash if account else DUMMY_PASSWORD_HASH) or not account:
        if account:
            account.failed_logins += 1
            if account.failed_logins >= 5:
                account.login_locked_until = now() + 300
                account.failed_logins = 0
            database.commit()
        return render(request, "auth.html", 401, error="Email or password is incorrect.", email=email)
    account.failed_logins = 0
    account.login_locked_until = 0
    old_token = request.cookies.get(COOKIE)
    if old_token and len(old_token) <= 80:
        database.execute(delete(LoginSession).where(LoginSession.token_hash == hash_token(old_token)))
    response = redirect("/dashboard")
    start_session(database, response, account.id)
    return response


@router.get("/register", include_in_schema=False)
def register_page(request: Request, database: Db):
    if authenticate(request, database):
        return redirect("/dashboard")
    return render(request, "auth.html", register=True)


@router.post("/register", dependencies=ORIGIN, include_in_schema=False)
def register(
    request: Request, database: Db, email: Email, password: Password,
    name: Annotated[str, Form(max_length=100)],
):
    name = name.strip()
    email = email.strip().lower()
    if not name or not EMAIL_PATTERN.fullmatch(email) or len(password) < 10:
        return render(
            request, "auth.html", 422, register=True, email=email, name=name,
            error="Enter your name, a valid email, and a password of at least 10 characters.",
        )
    account = Account(name=name, email=email, password_hash=passwords.hash(password), role="student")
    database.add(account)
    try:
        database.flush()
    except IntegrityError:
        database.rollback()
        return render(
            request, "auth.html", 409, register=True, email=email, name=name,
            error="This email is already registered. Sign in to continue.",
        )
    response = redirect("/dashboard")
    start_session(database, response, account.id)
    return response


@router.post("/logout", dependencies=ORIGIN, include_in_schema=False)
def logout(request: Request, database: Db):
    token = request.cookies.get(COOKIE)
    if token and len(token) <= 80:
        database.execute(delete(LoginSession).where(LoginSession.token_hash == hash_token(token)))
        database.commit()
    response = redirect("/login")
    response.delete_cookie(COOKIE)
    return response


@router.get("/dashboard", include_in_schema=False)
def dashboard(request: Request, database: Db, account: Current):
    classes_query = select(Classroom).order_by(Classroom.id.desc())
    exam_query = select(Exam, Classroom.name).join(Classroom).order_by(Exam.id.desc())
    if account.role == "teacher":
        classes_query = classes_query.where(Classroom.teacher_id == account.id)
        exam_query = exam_query.where(Classroom.teacher_id == account.id)
    else:
        classes_query = classes_query.join(Enrollment).where(Enrollment.student_id == account.id)
        exam_query = exam_query.join(Enrollment, Enrollment.classroom_id == Classroom.id).where(
            Enrollment.student_id == account.id, Exam.state != "draft"
        )
    classes = list(database.scalars(classes_query))
    rows = database.execute(exam_query).all()
    ids = [exam.id for exam, _ in rows]
    if account.role == "teacher":
        pending = dict(database.execute(
            select(Attempt.exam_id, func.count(Attempt.id))
            .where(Attempt.exam_id.in_(ids), Attempt.reviewed_at.is_(None))
            .group_by(Attempt.exam_id)
        ).all())
        exams = [(exam, label, exam_state(exam), pending.get(exam.id, 0)) for exam, label in rows]
        stats = [("Classrooms", len(classes)), ("Exams", len(exams)),
                 ("Awaiting review", sum(count for _, _, state, count in exams if state == "closed"))]
    else:
        attempts = {attempt.exam_id: attempt for attempt in database.scalars(
            select(Attempt).where(Attempt.exam_id.in_(ids), Attempt.student_id == account.id)
        )}
        exams = [(exam, label, exam_state(exam), attempts.get(exam.id)) for exam, label in rows]
        stats = [
            ("Classrooms", len(classes)),
            ("Open exams", sum(state == "open" and (not attempt or not attempt.submitted_at) for _, _, state, attempt in exams)),
            ("Published results", sum(state == "published" and bool(attempt) for _, _, state, attempt in exams)),
        ]
    return render(request, "dashboard.html", account=account, classes=classes, exams=exams, stats=stats)


@router.get("/health", tags=["System"])
def health(database: Db):
    database.scalar(select(1))
    return {"status": "ok"}
