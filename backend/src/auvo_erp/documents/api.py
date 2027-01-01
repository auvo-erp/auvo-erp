"""/api/company (Firmendaten, Logo), /api/document-kinds, /api/document-templates."""

import json
import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError, field_validator
from sqlalchemy import select, update

from ..access.deps import require
from ..auth.deps import Auth
from ..deps import Session
from ..fields.validation import raise_errors
from ..files.models import StoredFile
from ..files.service import read_file, save_file
from ..parties.schemas import normalize_vat_id
from . import odt
from .girocode import iban_valid
from .kinds import CORE_IMAGES, CORE_VARIABLES, KINDS
from .models import SMALL_BUSINESS_NOTE, CompanySettings, DocumentTemplate
from .pdf import PdfError
from .service import DocumentError, get_company, kind_def, preview_values, render_document

MANAGE = [require("settings.manage")]
router = APIRouter(tags=["Belege"])


def _download(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


def _clean(v):
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


# ---------- Firmendaten ----------


class CompanyIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    company_name: str | None = Field(None, max_length=200)
    street: str | None = Field(None, max_length=200)
    street2: str | None = Field(None, max_length=200)
    postal_code: str | None = Field(None, max_length=20)
    city: str | None = Field(None, max_length=100)
    country: str = Field("DE", pattern=r"^[A-Z]{2}$")
    phone: str | None = Field(None, max_length=50)
    fax: str | None = Field(None, max_length=50)
    email: EmailStr | None = None
    website: str | None = Field(None, max_length=200)
    managers: str | None = Field(None, max_length=200)
    tax_number: str | None = Field(None, max_length=30)
    vat_id: str | None = None
    register_court: str | None = Field(None, max_length=100)
    register_number: str | None = Field(None, max_length=50)
    bank_holder: str | None = Field(None, max_length=70)
    bank_name: str | None = Field(None, max_length=100)
    iban: str | None = None
    bic: str | None = None
    small_business: bool = False
    small_business_note: str | None = Field(None, max_length=500)

    @field_validator("*", mode="before")
    @classmethod
    def _empty(cls, v):
        return _clean(v)

    @field_validator("country", mode="before")
    @classmethod
    def _country(cls, v):
        return (v or "DE").upper()

    @field_validator("vat_id")
    @classmethod
    def _vat(cls, v):
        return normalize_vat_id(v)

    @field_validator("iban")
    @classmethod
    def _iban(cls, v):
        if v is None:
            return None
        v = re.sub(r"\s", "", v).upper()
        if not iban_valid(v):
            raise ValueError("IBAN ungültig (Prüfziffer oder Länge stimmt nicht)")
        return v

    @field_validator("bic")
    @classmethod
    def _bic(cls, v):
        if v is None:
            return None
        v = re.sub(r"\s", "", v).upper()
        if not re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?", v):
            raise ValueError("BIC ungültig (8 oder 11 Zeichen, z. B. BYLADEM1001)")
        return v


class CompanyOut(CompanyIn):
    email: str | None = None
    has_logo: bool = False
    # Standardtext, wenn small_business_note leer ist
    default_small_business_note: str = SMALL_BUSINESS_NOTE


def _company_out(c: CompanySettings | None) -> CompanyOut:
    if c is None:
        return CompanyOut()
    data = {k: getattr(c, k) for k in CompanyIn.model_fields}
    return CompanyOut.model_construct(**data, has_logo=c.logo_file_id is not None)


@router.get("/company", response_model=CompanyOut, dependencies=MANAGE)
async def get_company_settings(session: Session) -> CompanyOut:
    return _company_out(await get_company(session))


@router.put("/company", response_model=CompanyOut, dependencies=MANAGE)
async def put_company_settings(data: CompanyIn, session: Session) -> CompanyOut:
    company = await get_company(session)
    if company is None:
        company = CompanySettings()
        session.add(company)
    for key, value in data.model_dump().items():
        if getattr(company, key) != value:
            setattr(company, key, value)
    await session.commit()
    return _company_out(company)


LOGO_TYPES = {"image/png": "logo.png", "image/jpeg": "logo.jpg"}


@router.put("/company/logo", response_model=CompanyOut, dependencies=MANAGE)
async def put_logo(
    request: Request, session: Session, auth: Auth, file: Annotated[UploadFile, File()]
) -> CompanyOut:
    settings = request.app.state.settings
    limit = settings.logo_max_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise_errors([(("body", "file"), f"Logo höchstens {settings.logo_max_mb} MB")])
    media_type = odt.image_type(data)
    if media_type not in LOGO_TYPES:
        raise_errors([(("body", "file"), "Logo als PNG oder JPEG hochladen")])
    company = await get_company(session)
    if company is None:
        company = CompanySettings()
        session.add(company)
    old = company.logo_file_id
    stored = await save_file(
        session,
        settings,
        purpose="logo",
        filename=LOGO_TYPES[media_type],
        content_type=media_type,
        data=data,
        created_by=auth.user_id,
    )
    company.logo_file_id = stored.id
    await session.flush()
    if old is not None:
        await _delete_file(session, old)
    await session.commit()
    return _company_out(company)


async def _delete_file(session, file_id: uuid.UUID) -> None:
    stored = await session.get(StoredFile, file_id)
    if stored is not None:
        await session.delete(stored)


@router.get("/company/logo", dependencies=MANAGE)
async def get_logo(request: Request, session: Session) -> Response:
    company = await get_company(session)
    stored = (
        await session.get(StoredFile, company.logo_file_id)
        if company and company.logo_file_id
        else None
    )
    if stored is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kein Logo hinterlegt")
    return _download(await read_file(session, request.app.state.settings, stored), stored.filename)


@router.delete("/company/logo", response_model=CompanyOut, dependencies=MANAGE)
async def delete_logo(session: Session) -> CompanyOut:
    company = await get_company(session)
    if company is not None and company.logo_file_id is not None:
        old = company.logo_file_id
        company.logo_file_id = None
        await session.flush()
        await _delete_file(session, old)
        await session.commit()
    return _company_out(company)


# ---------- Belegarten ----------


class VariableOut(BaseModel):
    name: str
    description: str


class DocumentKindOut(BaseModel):
    key: str
    label: str
    variables: list[VariableOut]
    rows: dict[str, list[VariableOut]]
    images: list[VariableOut]
    has_builtin_template: bool


def _vars(d: dict[str, str]) -> list[VariableOut]:
    return [VariableOut(name=k, description=v) for k, v in d.items()]


@router.get("/document-kinds", response_model=list[DocumentKindOut], dependencies=MANAGE)
async def list_kinds(session: Session) -> list[DocumentKindOut]:
    from ..modules.tenant import active_modules, visible

    active = await active_modules(session)
    return [
        DocumentKindOut(
            key=k.key,
            label=k.label,
            variables=_vars(k.variables | CORE_VARIABLES),
            rows={name: _vars(cols) for name, cols in k.rows.items()},
            images=_vars(CORE_IMAGES),
            has_builtin_template=k.default_template is not None,
        )
        for k in sorted(KINDS.values(), key=lambda k: k.label)
        if visible(k.key, active)
    ]


@router.get("/document-kinds/{kind}/builtin-template", dependencies=MANAGE)
async def builtin_template(kind: str) -> Response:
    """Mitgelieferte Vorlage als Ausgangspunkt für eine eigene herunterladen."""
    definition = KINDS.get(kind)
    if definition is None or definition.default_template is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Keine mitgelieferte Vorlage")
    return _download(definition.default_template(), f"{kind}.odt")


# ---------- Vorlagen ----------


class TemplateCheck(BaseModel):
    """Ergebnis der Prüfung einer Vorlage gegen die Platzhalter ihrer Belegart."""

    placeholders: list[str]
    unknown: list[str]
    blocks: dict[str, list[str]]
    unknown_blocks: list[str]
    images: list[str]


class TemplateOut(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    notes: str | None
    is_default: bool
    archived: bool
    filename: str
    size: int
    created_at: datetime
    check: TemplateCheck


class TemplateMeta(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    kind: str
    name: str = Field(min_length=1, max_length=100)
    notes: str | None = None
    is_default: bool = False


class TemplatePatch(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(None, min_length=1, max_length=100)
    notes: str | None = None
    is_default: bool | None = None
    archived: bool | None = None


def check_template(kind: str, data: bytes) -> TemplateCheck:
    definition = kind_def(kind)
    info = odt.inspect_template(data)
    known = definition.known()
    unknown_blocks: list[str] = []
    for block, names in sorted(info.blocks.items()):
        columns = definition.rows.get(block)
        if columns is None:
            unknown_blocks.append(block)
            continue
        # In einer Zeile gelten ihre Spalten und alle übrigen Platzhalter
        unknown_blocks += [f"{block}: {n}" for n in sorted(names - set(columns) - known)]
    return TemplateCheck(
        placeholders=sorted(info.placeholders),
        unknown=sorted(info.placeholders - known),
        blocks={k: sorted(v) for k, v in info.blocks.items()},
        unknown_blocks=unknown_blocks,
        images=sorted(info.images & set(CORE_IMAGES)),
    )


async def _template_out(session, settings, t: DocumentTemplate) -> TemplateOut:
    stored = await session.get(StoredFile, t.file_id)
    assert stored is not None
    data = await read_file(session, settings, stored)
    return TemplateOut(
        id=t.id,
        kind=t.kind,
        name=t.name,
        notes=t.notes,
        is_default=t.is_default,
        archived=t.archived_at is not None,
        filename=stored.filename,
        size=stored.size,
        created_at=t.created_at,
        check=check_template(t.kind, data) if t.kind in KINDS else _empty_check(),
    )


def _empty_check() -> TemplateCheck:
    return TemplateCheck(placeholders=[], unknown=[], blocks={}, unknown_blocks=[], images=[])


async def _clear_default(session, kind: str, keep: uuid.UUID) -> None:
    await session.execute(
        update(DocumentTemplate)
        .where(
            DocumentTemplate.kind == kind,
            DocumentTemplate.id != keep,
            DocumentTemplate.is_default.is_(True),
        )
        .values(is_default=False)
    )


@router.get("/document-templates", response_model=list[TemplateOut], dependencies=MANAGE)
async def list_templates(
    request: Request, session: Session, kind: str | None = None, archived: bool = False
) -> list[TemplateOut]:
    stmt = select(DocumentTemplate).order_by(DocumentTemplate.kind, DocumentTemplate.name)
    if kind:
        stmt = stmt.where(DocumentTemplate.kind == kind)
    stmt = stmt.where(
        DocumentTemplate.archived_at.is_not(None)
        if archived
        else DocumentTemplate.archived_at.is_(None)
    )
    from ..modules.tenant import active_modules, visible

    active = await active_modules(session)
    settings = request.app.state.settings
    return [
        await _template_out(session, settings, t)
        for t in await session.scalars(stmt)
        if visible(t.kind, active)
    ]


@router.post(
    "/document-templates",
    response_model=TemplateOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=MANAGE,
)
async def upload_template(
    request: Request,
    session: Session,
    auth: Auth,
    data: Annotated[str, Form(description="TemplateMeta als JSON")],
    file: Annotated[UploadFile, File()],
) -> TemplateOut:
    settings = request.app.state.settings
    try:
        meta = TemplateMeta.model_validate(json.loads(data))
    except (ValueError, ValidationError) as exc:
        errors = exc.errors() if isinstance(exc, ValidationError) else []
        raise_errors(
            [
                (("body", *e["loc"]), "Name fehlt" if e["loc"] == ("name",) else "Ungültige Angabe")
                for e in errors
            ]
            or [(("body",), "Ungültige Daten")]
        )
    if meta.kind not in KINDS:
        raise_errors([(("body", "kind"), "Unbekannte Belegart")])
    limit = settings.template_max_mb * 1024 * 1024
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise_errors([(("body", "file"), f"Vorlage höchstens {settings.template_max_mb} MB")])
    try:
        check = check_template(meta.kind, content)
    except odt.TemplateError as exc:
        raise_errors([(("body", "file"), str(exc))])
    filename = file.filename or "vorlage.odt"
    if not filename.lower().endswith(".odt"):
        filename += ".odt"
    stored = await save_file(
        session,
        settings,
        purpose="template",
        filename=filename,
        content_type=odt.MIMETYPE,
        data=content,
        created_by=auth.user_id,
    )
    template = DocumentTemplate(
        kind=meta.kind,
        name=meta.name,
        notes=meta.notes or None,
        file_id=stored.id,
        is_default=False,
        created_by=auth.user_id,
    )
    session.add(template)
    await session.flush()
    if meta.is_default:
        # erst die bisherige Standardvorlage zurücksetzen (eindeutiger Index)
        await _clear_default(session, meta.kind, template.id)
        template.is_default = True
    await session.commit()
    await session.refresh(template)
    out = await _template_out(session, settings, template)
    out.check = check
    return out


async def _template(session, template_id: uuid.UUID) -> DocumentTemplate:
    template = await session.get(DocumentTemplate, template_id)
    if template is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vorlage nicht gefunden")
    return template


@router.patch("/document-templates/{template_id}", response_model=TemplateOut, dependencies=MANAGE)
async def patch_template(
    template_id: uuid.UUID, data: TemplatePatch, request: Request, session: Session
) -> TemplateOut:
    template = await _template(session, template_id)
    if data.name is not None:
        template.name = data.name
    if "notes" in data.model_fields_set:
        template.notes = data.notes or None
    if data.archived is not None:
        template.archived_at = datetime.now(UTC) if data.archived else None
        if data.archived:
            template.is_default = False
    if data.is_default is not None:
        if data.is_default and template.archived_at is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Archivierte Vorlagen können nicht Standard sein"
            )
        if data.is_default:
            await _clear_default(session, template.kind, template.id)
            await session.flush()
        template.is_default = data.is_default
    await session.commit()
    await session.refresh(template)
    return await _template_out(session, request.app.state.settings, template)


@router.get("/document-templates/{template_id}/file", dependencies=MANAGE)
async def download_template(template_id: uuid.UUID, request: Request, session: Session) -> Response:
    template = await _template(session, template_id)
    stored = await session.get(StoredFile, template.file_id)
    assert stored is not None
    return _download(await read_file(session, request.app.state.settings, stored), stored.filename)


@router.post("/document-kinds/{kind}/preview", dependencies=MANAGE)
async def preview(
    kind: str,
    request: Request,
    session: Session,
    auth: Auth,
    template_id: uuid.UUID | None = None,
) -> Response:
    """Vorschau als PDF: jeder Platzhalter zeigt seinen Namen, Firmenlogo und GiroCode echt."""
    if kind not in KINDS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unbekannte Belegart")
    if template_id is not None:
        template = await _template(session, template_id)
        if template.kind != kind:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Vorlage nicht gefunden")
    values, rows = preview_values(KINDS[kind])
    try:
        pdf = await render_document(
            session,
            request.app.state.settings,
            kind=kind,
            values=values,
            rows=rows,
            payment=(Decimal("0.01"), "Vorschau"),
            template_id=template_id,
        )
    except DocumentError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except PdfError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    return _download(pdf, f"Vorschau {KINDS[kind].label}.pdf")
