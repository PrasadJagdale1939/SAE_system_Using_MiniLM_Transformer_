from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints
from starlette.exceptions import HTTPException

from .classroom import routes, student, teacher
from .classroom.views import DIRECTORY, redirect, render

app = FastAPI(
    title="Automatic Subjective Answer Evaluation System",
    description="Teacher-reviewed subjective exams and practice grading.",
    version="2.0.0",
)

INDEX = Path(__file__).with_name("index.html")
app.mount("/assets", StaticFiles(directory=DIRECTORY / "static"), name="assets")
app.include_router(routes.router)
app.include_router(teacher.router)
app.include_router(student.router)


def browser_page(request: Request) -> bool:
    return "text/html" in request.headers.get("accept", "")


@app.exception_handler(HTTPException)
async def handle_http_error(request: Request, error: HTTPException):
    if error.status_code == 303:
        return redirect(error.headers["Location"])
    if browser_page(request):
        return render(request, "error.html", error.status_code, message=error.detail, code=error.status_code)
    return await http_exception_handler(request, error)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, error: RequestValidationError):
    if browser_page(request):
        return render(request, "error.html", 422, message="Check the form fields and try again.", code=422)
    return await request_validation_exception_handler(request, error)


class GradeRequest(BaseModel):
    reference_answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
    student_answer: Annotated[str, StringConstraints(strip_whitespace=True, max_length=10000)]
    max_score: Annotated[int, Field(strict=True, ge=1, le=32767)] = 5


class GradeResponse(BaseModel):
    suggested_score: int
    max_score: int
    cosine_similarity: float
    length_penalty_applied: bool


@app.get("/practice", response_class=FileResponse, include_in_schema=False)
def demo() -> FileResponse:
    return FileResponse(INDEX, media_type="text/html; charset=utf-8")


@app.post("/api/grade")
def grade(request: GradeRequest) -> GradeResponse:
    from .scoring import grade_answer

    result = grade_answer(request.reference_answer, request.student_answer, request.max_score)
    return GradeResponse(
        suggested_score=result.score,
        max_score=request.max_score,
        cosine_similarity=round(result.similarity, 4),
        length_penalty_applied=result.length_penalty_applied,
    )
