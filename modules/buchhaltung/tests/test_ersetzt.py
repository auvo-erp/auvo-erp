"""Buchhaltung ersetzt Konten und EÜR: Die Zuordnungen beim Umzug (Kern 0.36, `auvo-erp
migrate`) zeigen auf Rechte, Schlüssel und Einstellungen, die es im neuen Modul gibt."""

from auvo_erp.modules.replace import _new_key, _permission

from auvo_erp_buchhaltung import BuchhaltungModul
from auvo_erp_buchhaltung.settings import BuchhaltungSettings

MANIFEST = BuchhaltungModul.manifest

# Rechte, Einstellungen, Belegart und Widget der alten Module (Konten 0.1.1, EÜR 0.2.0)
OLD_PERMISSIONS = {
    "konten": ["konten.read", "konten.manage", "konten.*"],
    "eur": ["eur.read", "eur.manage", "eur.*"],
}
OLD_SETTINGS = ["chart", "purchase", "revenue", "revenue_small_business", "small_business_years"]


def test_rechte_ziehen_auf_vorhandene_rechte(api):
    known = {p["key"] for p in api.get("/api/access/permissions").json()}
    for old_id, permissions in OLD_PERMISSIONS.items():
        for permission in permissions:
            new = _permission(MANIFEST, old_id, permission)
            assert new in known or new.endswith(".*"), new
    assert _permission(MANIFEST, "eur", "eur.read") == "buchhaltung.eur.read"
    assert _permission(MANIFEST, "konten", "konten.manage") == "buchhaltung.konten.manage"


def test_belegart_und_widget(api):
    kinds = {k["key"] for k in api.get("/api/document-kinds").json()}
    assert _new_key(MANIFEST, "eur", "eur.bericht") == "buchhaltung.bericht"
    assert "buchhaltung.bericht" in kinds
    # Widget-Schlüssel steht im Frontend (index.tsx: key "gewinn" → buchhaltung.gewinn)
    assert _new_key(MANIFEST, "eur", "eur.gewinn") == "buchhaltung.gewinn"


def test_einstellungen_beider_module_im_neuen_modell():
    assert set(OLD_SETTINGS) <= set(BuchhaltungSettings.model_fields)
    assert MANIFEST.replace_settings == {}  # gleiche Namen, keine Zuordnung nötig


def test_seiten_und_ersetzte_module():
    assert MANIFEST.replaces == ["konten", "eur"]
    assert MANIFEST.replace_paths == {"/konten": "/buchhaltung/konten", "/eur": "/buchhaltung"}
