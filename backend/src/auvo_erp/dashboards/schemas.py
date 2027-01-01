"""Form eines Dashboards. Welche Widgets es gibt, weiß nur das Frontend; hier nur Grenzen."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

COLUMNS = 12
MAX_ITEMS = 40

WidgetKey = Annotated[
    str, StringConstraints(pattern=r"^[a-z0-9_-]+(\.[a-z0-9_-]+)+$", max_length=100)
]
ConfigKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
ConfigValue = Annotated[str, StringConstraints(max_length=200)] | int | float | bool | None


class WidgetItem(BaseModel):
    # eindeutig im Dashboard (vom Frontend vergeben)
    id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
    # "<modul>.<name>", z. B. "core.system" oder "rechnungen.offen"
    widget: WidgetKey
    x: int = Field(ge=0, lt=COLUMNS)
    y: int = Field(ge=0, le=1000)
    w: int = Field(ge=1, le=COLUMNS)
    h: int = Field(ge=1, le=20)
    config: dict[ConfigKey, ConfigValue] = Field(default_factory=dict, max_length=20)

    @model_validator(mode="after")
    def _inside(self) -> "WidgetItem":
        if self.x + self.w > COLUMNS:
            raise ValueError(f"Widget ragt über die {COLUMNS} Spalten hinaus")
        return self


class DashboardIn(BaseModel):
    items: list[WidgetItem] = Field(max_length=MAX_ITEMS)

    @model_validator(mode="after")
    def _unique(self) -> "DashboardIn":
        ids = [i.id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Widget-IDs müssen eindeutig sein")
        return self


class DashboardOut(BaseModel):
    items: list[WidgetItem]
    # user: eigenes; role: Vorlage der Rolle `role_name`; default: Standardauswahl des Frontends
    source: Literal["user", "role", "default"]
    role_name: str | None = None


class TemplateInfo(BaseModel):
    role_id: str
    role_name: str
    # irgendeine Vorlage (Haupt-Dashboard oder Bereich)
    has_template: bool
    # Bereiche mit Vorlage, z. B. ["main", "verkauf"] (seit 0.40)
    areas: list[str] = []
