"""API-Schemas für Konten."""

from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from .chart import EUR_CODES


def _clean(v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


Label = Annotated[Annotated[str, Field(max_length=200)] | None, BeforeValidator(_clean)]


def _code(v: Any) -> Any:
    v = _clean(v)
    if v is not None and v not in EUR_CODES:
        raise ValueError("Unbekannter EÜR-Code")
    return v


EurCode = Annotated[str | None, BeforeValidator(_code)]


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class AccountCreate(_Base):
    """Eigenes Konto."""

    number: Annotated[str, Field(pattern=r"^\d{4,8}$")]
    label: Annotated[str, Field(min_length=1, max_length=200)]
    eur_code: Annotated[str, BeforeValidator(_code)]


class AccountPatch(_Base):
    """Bezeichnung und EÜR-Code (leer = wie im Kontenrahmen), ausblenden."""

    label: Label = None
    eur_code: EurCode = None
    hidden: bool | None = None


class AccountOut(BaseModel):
    number: str
    label: str
    eur_code: str | None
    eur_label: str | None
    group: str | None
    own: bool
    changed: bool
    hidden: bool
    standard_label: str | None = None  # Bezeichnung laut Kontenrahmen (bei Standardkonten)
    standard_eur_code: str | None = None


class EurCodeOut(BaseModel):
    code: str
    label: str
    group: str
    group_label: str
