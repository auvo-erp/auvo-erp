"""Manifest: was ein Modul über sich selbst angibt."""

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, Field, field_validator, model_validator


class ModuleManifest(BaseModel):
    # Technischer Schlüssel, Teil der API-Pfade (/api/<id>/...); nach Veröffentlichung nicht ändern
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    name: str
    version: str
    # Kompatible Kern-Versionen als PEP-440-Angabe, z. B. ">=0.1,<0.2"
    core: str = ">=0.1"
    # IDs anderer Module, die aktiv sein müssen
    depends: list[str] = Field(default_factory=list)
    # Module, die dieses ersetzt (seit Kern 0.36, z. B. beim Zusammenlegen): `auvo-erp migrate`
    # übernimmt einmalig Freischaltung, Einstellungen, Rechte, Aufgaben, Nummernkreise,
    # Belegarten, Feldobjekte, Widgets und Favoriten; die Tabellen übernimmt das Modul in seiner
    # Migration (`migration_utils.adopt_table`). Anleitung in docs/module.md.
    replaces: list[str] = Field(default_factory=list)
    # Rechte: altes Modul → neues Präfix, z. B. {"rechnungsimport": "eingangsrechnungen.import"}
    # (Standard "<neu>.<alt>"; Rechte bleiben so fein wie vorher)
    replace_permissions: dict[str, str] = Field(default_factory=dict)
    # Schlüssel von Nummernkreisen, Belegarten, Feldobjekten, Aufgaben und Widgets:
    # "<alt>.<x>" → "<neu>.<y>" (Standard "<neu>.<x>")
    replace_keys: dict[str, str] = Field(default_factory=dict)
    # Einstellungen: "<alt>.<schlüssel>" → "<schlüssel im neuen Modul>" (Standard gleicher Name)
    replace_settings: dict[str, str] = Field(default_factory=dict)
    # Seitenpfade für Favoriten: "/<alt>" → "/<neu>/…" (Anfang des Pfads; ohne Angabe bleiben sie)
    replace_paths: dict[str, str] = Field(default_factory=dict)
    license: str = "GPL-3.0-or-later"
    author: str = ""
    description: str = ""

    @field_validator("version")
    @classmethod
    def _valid_version(cls, v: str) -> str:
        try:
            Version(v)
        except InvalidVersion as exc:
            raise ValueError(f"Ungültige Version: {v}") from exc
        return v

    @field_validator("core")
    @classmethod
    def _valid_core(cls, v: str) -> str:
        try:
            SpecifierSet(v)
        except InvalidSpecifier as exc:
            raise ValueError(f"Ungültige Kern-Versionsangabe: {v}") from exc
        return v

    @model_validator(mode="after")
    def _valid_replaces(self) -> "ModuleManifest":
        for old in self.replaces:
            if old == self.id:
                raise ValueError("Ein Modul kann sich nicht selbst ersetzen")
            if old in self.depends:
                raise ValueError(
                    f"Modul {old} kann nicht zugleich ersetzt und vorausgesetzt werden"
                )
        for old, prefix in self.replace_permissions.items():
            if old not in self.replaces:
                raise ValueError(f"replace_permissions: {old} wird nicht ersetzt")
            if prefix != self.id and not prefix.startswith(f"{self.id}."):
                raise ValueError(
                    f"replace_permissions: Präfix muss mit '{self.id}' beginnen: {prefix}"
                )
        for old, new in self.replace_keys.items():
            if old.split(".", 1)[0] not in self.replaces or "." not in old:
                raise ValueError(f"replace_keys: {old} gehört keinem ersetzten Modul")
            if not new.startswith(f"{self.id}."):
                raise ValueError(f"replace_keys: {new} muss mit '{self.id}.' beginnen")
        for old in self.replace_settings:
            if old.split(".", 1)[0] not in self.replaces or "." not in old:
                raise ValueError(f"replace_settings: {old} gehört keinem ersetzten Modul")
        return self

    def supports_core(self, core_version: str) -> bool:
        return Version(core_version) in SpecifierSet(self.core)
