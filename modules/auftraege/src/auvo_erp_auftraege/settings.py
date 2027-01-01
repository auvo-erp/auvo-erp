"""Einstellungen des Moduls je Mandant (System → Module → Aufträge)."""

from typing import Annotated

from auvo_erp import core_api
from pydantic import BaseModel, Field, StringConstraints


class AuftraegeSettings(BaseModel):
    approval_label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        "Freigabe",
        max_length=40,
        title="Bezeichnung der Freigabe",
        description="So heißt die Freigabe von Dateien am Auftrag und für Kunden im Portal, "
        "z. B. „Druckfreigabe“ oder „Planfreigabe“.",
    )


async def approval_label(session) -> str:
    # ohne Geheimnisse, die Servereinstellungen braucht es daher nicht
    conf = await core_api.module_settings(session, "auftraege", AuftraegeSettings)
    return conf.approval_label
