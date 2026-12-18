"""Swing paper book (backend/swing_paper.py): read its record, and switch it on or off. Paper only."""

from fastapi import APIRouter
from pydantic import BaseModel

from backend import swing_paper
from backend.db import set_setting

router = APIRouter(prefix="/api/swing-paper", tags=["swing-paper"])


@router.get("/summary")
def summary():
    return swing_paper.summary()


class Switch(BaseModel):
    enabled: bool


@router.put("/enabled")
def set_enabled(body: Switch):
    set_setting("swing_paper_enabled", "1" if body.enabled else "0")
    return swing_paper.summary()
