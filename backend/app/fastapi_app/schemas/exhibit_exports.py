"""Pydantic response models for exhibit_exports router."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ExecutionDashboardResponse(BaseModel):
    exhibition: Any
    checklist: Any
    info_requests: Any
    shipments: Any
    loans: Any
    budget: Any
    generated_at: str
