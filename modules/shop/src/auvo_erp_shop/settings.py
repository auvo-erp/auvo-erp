"""Einstellungen des Moduls je Mandant (Einstellungen → Module → Shop)."""

from pydantic import BaseModel, Field


class ShopSettings(BaseModel):
    push_products: bool = Field(
        True,
        title="Artikel in den Shop schreiben",
        description="Für den Shop freigegebene Artikel und Varianten anlegen und Name, "
        "Beschreibung, Preis und EAN aus dem ERP pflegen (das ERP führt die Artikel)",
    )
    new_products_active: bool = Field(
        False,
        title="Neue Artikel im Shop gleich aktiv",
        description="Sonst legt der Abgleich neue Artikel inaktiv an, damit Bilder im "
        "Shop ergänzt werden können",
    )
    push_categories: bool = Field(
        True,
        title="Kategorien in den Shop schreiben",
        description="Kategoriebaum unter der Startkategorie des Verkaufskanals und die "
        "Kategorien der Artikel aus dem ERP pflegen (der erste Abgleich übernimmt sie aus "
        "dem Shop)",
    )
    push_stock: bool = Field(
        True,
        title="Bestand in den Shop schreiben",
        description="Verfügbarer Bestand (Bestand − Reservierungen) je Artikel bzw. Variante",
    )
    pull_orders: bool = Field(
        True,
        title="Bestellungen als Aufträge übernehmen",
        description="Nicht stornierte Bestellungen ab dem Stichtag der Verbindung",
    )
    auto_confirm_orders: bool = Field(
        True,
        title="Vollständige Bestellungen automatisch bestätigen",
        description="Nur wenn alle Artikel zugeordnet sind und die Summe mit dem Shop "
        "übereinstimmt; sonst bleibt der Auftrag ein Entwurf",
    )
    push_status: bool = Field(
        True,
        title="Erledigte Aufträge an den Shop melden",
        description="„Erledigt“ im ERP: Lieferung versandt, Bestellung abgeschlossen",
    )
