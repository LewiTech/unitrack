"""Az `/api/v1` router osszeallitasa."""

from __future__ import annotations

from fastapi import APIRouter

from app.api import routes_content, routes_study

router = APIRouter()
router.include_router(routes_study.router)
router.include_router(routes_content.router)
