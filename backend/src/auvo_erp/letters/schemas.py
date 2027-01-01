"""API-Schemas für Briefe an Kunden und Briefvorlagen."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class LetterIn(BaseModel):
    contact_id: uuid.UUID | None = None
    letter_date: date
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=20000)


class LetterOut(BaseModel):
    id: uuid.UUID
    party_id: uuid.UUID
    contact_id: uuid.UUID | None
    contact_name: str | None
    letter_date: date
    subject: str
    body: str
    filename: str
    size: int
    author: str | None
    created_at: datetime


class LetterRenderIn(BaseModel):
    template_id: uuid.UUID
    contact_id: uuid.UUID | None = None


class LetterRenderOut(BaseModel):
    subject: str
    body: str


class LetterTemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=20000)


class LetterTemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    subject: str
    body: str
    archived_at: datetime | None


class LetterTemplatePreviewIn(BaseModel):
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=20000)
