import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.templating import Jinja2Templates
from starlette.responses import RedirectResponse

DIRECTORY = Path(__file__).parent
templates = Jinja2Templates(directory=str(DIRECTORY / "templates"))


def date_label(timestamp: int | None) -> str:
    if not timestamp:
        return "—"
    zone = ZoneInfo(os.getenv("SAE_TIMEZONE", "Asia/Kolkata"))
    return datetime.fromtimestamp(timestamp, zone).strftime("%d %b %Y · %I:%M %p %Z")


templates.env.filters["date"] = date_label


def render(request: Request, template: str, status: int = 200, **context):
    response = templates.TemplateResponse(
        request=request,
        name=template,
        context=context,
        status_code=status,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303, headers={"Cache-Control": "no-store"})
