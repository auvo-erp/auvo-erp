"""REST-API für Konten: /api/buchhaltung/konten/…"""

from typing import Literal

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .. import public
from .chart import CHARTS, EUR_CODES, GROUPS
from .models import LedgerAccount
from .schemas import AccountCreate, AccountOut, AccountPatch, EurCodeOut

READ = [core_api.require("buchhaltung.konten.read")]
MANAGE = [core_api.require("buchhaltung.konten.manage")]

router = APIRouter(prefix="/konten", tags=["Konten"])
Group = Literal["income", "expense", "neutral", "private"]


async def _standard(session) -> dict:
    chart = CHARTS[(await public.settings(session)).chart]
    return {a.number: a for a in chart}


def _out(info: public.AccountInfo, standard: dict) -> AccountOut:
    std = standard.get(info.number)
    return AccountOut(
        **info.__dict__,
        standard_label=std.label if std else None,
        standard_eur_code=std.eur_code if std else None,
    )


async def _row(session, number: str) -> LedgerAccount | None:
    return await session.scalar(select(LedgerAccount).where(LedgerAccount.number == number))


@router.get("/eur-codes", response_model=list[EurCodeOut], dependencies=READ)
async def eur_codes() -> list[EurCodeOut]:
    return [
        EurCodeOut(code=k, label=v.label, group=v.group, group_label=GROUPS[v.group])
        for k, v in EUR_CODES.items()
    ]


@router.get("/accounts", response_model=list[AccountOut], dependencies=READ)
async def list_accounts(
    session: core_api.Session,
    q: str = "",
    group: Group | None = None,
    hidden: bool = False,
    changed: bool = False,
) -> list[AccountOut]:
    """Konten; `hidden` zeigt auch ausgeblendete, `changed` nur angepasste und eigene."""
    standard = await _standard(session)
    items = await public.accounts(session, include_hidden=hidden)
    q = q.strip().lower()
    return [
        _out(a, standard)
        for a in items
        if (group is None or a.group == group)
        and (not changed or a.changed or a.own)
        and (not q or a.number.startswith(q) or q in a.label.lower())
    ]


@router.post("/accounts", response_model=AccountOut, status_code=201, dependencies=MANAGE)
async def create_account(data: AccountCreate, session: core_api.Session) -> AccountOut:
    standard = await _standard(session)
    if data.number in standard or await _row(session, data.number) is not None:
        core_api.raise_errors([(("body", "number"), "Kontonummer gibt es schon")])
    session.add(
        LedgerAccount(number=data.number, own=True, label=data.label, eur_code=data.eur_code)
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Kontonummer gibt es schon") from exc
    return _out(await public.get_account(session, data.number), standard)


@router.patch("/accounts/{number}", response_model=AccountOut, dependencies=MANAGE)
async def update_account(number: str, data: AccountPatch, session: core_api.Session) -> AccountOut:
    standard = await _standard(session)
    row = await _row(session, number)
    if number not in standard and (row is None or not row.own):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Konto nicht gefunden")
    sent = data.model_fields_set
    if row is not None and row.own:
        if "label" in sent and data.label is None:
            core_api.raise_errors([(("body", "label"), "Eigene Konten brauchen eine Bezeichnung")])
        if "eur_code" in sent and data.eur_code is None:
            core_api.raise_errors([(("body", "eur_code"), "Eigene Konten brauchen einen EÜR-Code")])
    if row is None:
        row = LedgerAccount(number=number)
        session.add(row)
    std = standard.get(number)
    if "label" in sent:
        # gleich wie im Kontenrahmen = keine Anpassung
        row.label = None if std and data.label == std.label else data.label
    if "eur_code" in sent:
        row.eur_code = None if std and data.eur_code == std.eur_code else data.eur_code
    if data.hidden is not None:
        row.hidden = data.hidden
    if not row.own and not (row.label or row.eur_code or row.hidden):
        # nichts mehr angepasst: Zeile entfällt
        if row in session.new:
            session.expunge(row)
        else:
            await session.delete(row)
    await session.commit()
    return _out(await public.get_account(session, number), standard)


@router.delete("/accounts/{number}/changes", status_code=204, dependencies=MANAGE)
async def reset_account(number: str, session: core_api.Session) -> Response:
    """Anpassungen eines Standardkontos verwerfen (eigene Konten nur ausblenden)."""
    row = await _row(session, number)
    if row is None or row.own:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Keine Anpassung an diesem Konto")
    await session.delete(row)
    await session.commit()
    return Response(status_code=204)
