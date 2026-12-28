"""
GET /waiting: what is waiting on whoever lives here, as counts and one line
(seren_workbench.waiting). A carabiner's bookmark hook asks this at session
start. Behind the bearer like every other route.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from ..waiting import waiting

router = APIRouter(tags=["waiting"])


@router.get("/waiting")
async def what_is_waiting(request: Request):
    return await waiting(getattr(request.app.state, "upstreams", None))
