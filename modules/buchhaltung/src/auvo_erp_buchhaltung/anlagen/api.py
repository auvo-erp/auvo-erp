"""REST-API des Anlagenverzeichnisses: /api/buchhaltung/anlagen (seit 0.64)."""

import uuid
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Query, Response, status

from .. import public as konten
from ..eur.compute import form_for
from . import calc, service
from .models import FixedAsset
from .schemas import AssetIn, AssetOut, AveuerLineOut, CandidateOut, RegisterOut, YearOut

READ = [core_api.require("buchhaltung.eur.read")]
MANAGE = [core_api.require("buchhaltung.eur.manage")]

router = APIRouter(prefix="/anlagen", tags=["Anlagenverzeichnis"])
Year = Query(ge=2000, le=2100)


def _out(a: FixedAsset, year: int) -> AssetOut:
    data = a.calc()
    value = calc.year_value(data, year)
    rows = calc.schedule(data, max(calc.last_year(data), data.first_year))
    fields = {name: getattr(a, name) for name in AssetIn.model_fields}
    return AssetOut(
        **fields,
        id=a.id,
        value=YearOut.model_validate(value) if value else None,
        schedule=[YearOut.model_validate(v) for v in rows],
    )


def _apply(a: FixedAsset, data: AssetIn) -> None:
    fields = data.model_dump()
    fields["special"] = {str(y): str(v) for y, v in sorted(data.special.items()) if v}
    if data.method == "full":
        fields["life_years"] = None
    if data.disposed_on is None:
        fields["disposal"] = None
    for name, value in fields.items():
        setattr(a, name, value)
    core_api.raise_errors([(("body", f), msg) for f, msg in calc.problems(a.calc())])


async def _get(session, asset_id: uuid.UUID) -> FixedAsset:
    a = await session.get(FixedAsset, asset_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Anlagegut nicht gefunden")
    return a


@router.get("", response_model=RegisterOut, dependencies=READ)
async def register(session: core_api.Session, year: int = Year) -> RegisterOut:
    """Alle Anlagegüter mit den Werten des Jahres und die Zeilen der Anlage AVEÜR."""
    form = form_for(year)
    st = await konten.settings(session)
    return RegisterOut(
        year=year,
        form_year=form.year,
        small_business=st.small_business(year),
        assets=[_out(a, year) for a in await service.assets(session)],
        lines=[
            AveuerLineOut.model_validate(ln)
            for ln in service.aveuer(form, await service.values(session, year))
        ],
    )


@router.get("/candidates", response_model=list[CandidateOut], dependencies=READ)
async def candidates(session: core_api.Session) -> list[CandidateOut]:
    """Käufe auf Anlagekonten (Eingangsrechnungen), die im Verzeichnis noch fehlen."""
    return [CandidateOut.model_validate(c) for c in await service.candidates(session)]


@router.get("/register.csv", dependencies=READ)
async def register_csv(session: core_api.Session, year: int = Year) -> Response:
    text = service.assets_csv(await service.values(session, year))
    return Response(
        content=("\ufeff" + text).encode(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + url_quote(f"Anlagenverzeichnis-{year}.csv"),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("", response_model=AssetOut, status_code=201, dependencies=MANAGE)
async def create(data: AssetIn, session: core_api.Session, year: int = Year) -> AssetOut:
    a = FixedAsset()
    _apply(a, data)
    session.add(a)
    await session.commit()
    await session.refresh(a)
    return _out(a, year)


@router.put("/{asset_id}", response_model=AssetOut, dependencies=MANAGE)
async def update(
    asset_id: uuid.UUID, data: AssetIn, session: core_api.Session, year: int = Year
) -> AssetOut:
    a = await _get(session, asset_id)
    _apply(a, data)
    await session.commit()
    await session.refresh(a)
    return _out(a, year)


@router.delete("/{asset_id}", status_code=204, dependencies=MANAGE)
async def delete(asset_id: uuid.UUID, session: core_api.Session) -> Response:
    """Nur für Fehleingaben; ein verkauftes oder entsorgtes Gut bekommt einen Abgang."""
    await session.delete(await _get(session, asset_id))
    await session.commit()
    return Response(status_code=204)
