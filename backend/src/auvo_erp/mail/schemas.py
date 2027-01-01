"""Schemas für Mailkonten, Vorlagen und Postausgang."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

# Zwecke des Kerns; Module ergänzen später eigene (z. B. invoice, offer)
PURPOSES: dict[str, str] = {
    "system": "Systemmails (Einladungen, Passwort, Hinweise)",
    "general": "Allgemein (wenn für einen Zweck kein eigenes Konto da ist)",
    "invoice": "Rechnungen",
    "offer": "Angebote und Aufträge",
}


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MailAccountOut(_Base):
    id: uuid.UUID
    purpose: str
    host: str
    port: int
    security: Literal["starttls", "ssl"]
    username: str | None
    has_password: bool
    from_name: str
    from_address: str
    reply_to: str | None
    signature: str | None
    is_active: bool


class _AccountFields(BaseModel):
    @field_validator("host", "from_name", check_fields=False)
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Bitte ausfüllen")
        return v

    @field_validator("purpose", check_fields=False)
    @classmethod
    def _purpose(cls, v: str | None) -> str | None:
        if v is not None and v not in PURPOSES:
            raise ValueError("Unbekannter Zweck")
        return v

    @field_validator("from_address", "reply_to", check_fields=False)
    @classmethod
    def _lower(cls, v: str | None) -> str | None:
        return v.lower() if v else v


class MailAccountIn(_AccountFields):
    purpose: str
    host: str = Field(max_length=255)
    port: int = Field(ge=1, le=65535)
    security: Literal["starttls", "ssl"] = "starttls"
    username: str | None = Field(default=None, max_length=255)
    # Nur schreiben; leer lassen = kein Passwort
    password: str | None = Field(default=None, max_length=500)
    from_name: str = Field(max_length=100)
    from_address: EmailStr
    reply_to: EmailStr | None = None
    signature: str | None = Field(default=None, max_length=2000)
    is_active: bool = True


class MailAccountPatch(_AccountFields):
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    security: Literal["starttls", "ssl"] | None = None
    username: str | None = Field(default=None, max_length=255)
    # Nicht angeben = unverändert; "" = Passwort entfernen
    password: str | None = Field(default=None, max_length=500)
    from_name: str | None = Field(default=None, max_length=100)
    from_address: EmailStr | None = None
    reply_to: EmailStr | None = None
    signature: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


class TestMailIn(BaseModel):
    to: EmailStr


class PurposeOut(BaseModel):
    key: str
    label: str


class TemplateOut(BaseModel):
    key: str
    label: str
    description: str
    purpose: str
    kind: str
    subject: str
    body: str
    customized: bool
    default_subject: str
    default_body: str
    variables: dict[str, str]


class TemplateIn(BaseModel):
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=20000)


class PreviewOut(BaseModel):
    subject: str
    body: str
    html: str


class OutboxItem(_Base):
    id: uuid.UUID
    purpose: str
    kind: str
    category: str
    status: str
    from_address: str | None
    to_addrs: list[str]
    cc_addrs: list[str]
    subject: str
    template_key: str | None
    party_id: uuid.UUID | None
    user_id: uuid.UUID | None
    created_at: datetime
    send_after: datetime
    attempts: int
    last_error: str | None
    sent_at: datetime | None


class OutboxDetail(OutboxItem):
    bcc_addrs: list[str]
    body_text: str
    body_html: str | None
    message_id: str | None


class OutboxList(BaseModel):
    items: list[OutboxItem]
    total: int
    limit: int
    offset: int


class CustomerTemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    purpose: str = "general"
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=20000)

    @field_validator("purpose")
    @classmethod
    def _purpose(cls, v: str) -> str:
        if v not in PURPOSES or v == "system":
            raise ValueError("Unbekanntes Mailkonto")
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Bitte ausfüllen")
        return v


class CustomerTemplateOut(_Base):
    id: uuid.UUID
    name: str
    purpose: str
    subject: str
    body: str
    archived_at: datetime | None


class CustomerTemplatePreviewIn(BaseModel):
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=20000)
