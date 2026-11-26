import os
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from fastapi import HTTPException
from sqlalchemy import ForeignKey, JSON, String, UniqueConstraint, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import NullPool


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "sae_accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(8))
    failed_logins: Mapped[int] = mapped_column(default=0)
    login_locked_until: Mapped[int] = mapped_column(default=0)


class LoginSession(Base):
    __tablename__ = "sae_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("sae_accounts.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[int] = mapped_column(index=True)


class Classroom(Base):
    __tablename__ = "sae_classrooms"
    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("sae_accounts.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(1000))
    code: Mapped[str] = mapped_column(String(12), unique=True)


class Enrollment(Base):
    __tablename__ = "sae_enrollments"
    classroom_id: Mapped[int] = mapped_column(ForeignKey("sae_classrooms.id"), primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("sae_accounts.id"), primary_key=True, index=True)


class Exam(Base):
    __tablename__ = "sae_exams"
    id: Mapped[int] = mapped_column(primary_key=True)
    classroom_id: Mapped[int] = mapped_column(ForeignKey("sae_classrooms.id"), index=True)
    title: Mapped[str] = mapped_column(String(140))
    instructions: Mapped[str] = mapped_column(String(2000))
    duration_minutes: Mapped[int]
    # Question order becomes immutable when the exam opens.
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String(12), default="draft")
    deadline: Mapped[int | None]
    closed_at: Mapped[int | None]
    published_at: Mapped[int | None]


class Attempt(Base):
    __tablename__ = "sae_attempts"
    __table_args__ = (UniqueConstraint("exam_id", "student_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("sae_exams.id"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("sae_accounts.id"), index=True)
    started_at: Mapped[int]
    submitted_at: Mapped[int | None]
    reviewed_at: Mapped[int | None]
    answers: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    suggestions: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    grades: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    revision: Mapped[int] = mapped_column(default=0)


@lru_cache(maxsize=4)
def make_engine(url: str) -> Engine:
    if url.startswith(("postgres://", "postgresql://")):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]
    if url.startswith("sqlite:"):
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})

        @event.listens_for(engine, "connect")
        def sqlite_settings(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        return engine
    return create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 5})


def engine() -> Engine:
    url = os.getenv("SAE_DATABASE_URL")
    if os.getenv("VERCEL") and (not url or url.startswith("sqlite")):
        raise HTTPException(503, "Set SAE_DATABASE_URL to a persistent PostgreSQL database.")
    return make_engine(url or "sqlite:///sae-classroom.sqlite3")


def init_db() -> None:
    Base.metadata.create_all(engine())


def session() -> Iterator[Session]:
    with Session(engine(), expire_on_commit=False) as database:
        yield database


def write_transaction(database: Session) -> None:
    # SQLite ignores SELECT FOR UPDATE. Acquire its write lock before reading exam state.
    if database.get_bind().dialect.name == "sqlite":
        database.connection().exec_driver_sql("BEGIN IMMEDIATE")
