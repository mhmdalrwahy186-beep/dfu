from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException, Request

from app.core.timeutils import parse_iso


def get_container(request: Request):
    return request.app.state.container


def parse_dt(v: str | None, field: str = "date") -> datetime | None:
    if v is None or v == "":
        return None
    d = parse_iso(v)
    if d is None:
        raise HTTPException(422, f"invalid {field}: expected ISO-8601")
    return d
