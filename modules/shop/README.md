# AuVo ERP – Modul Shop

Shop-Anbindung für [AuVo ERP](../../README.md) (GPL-3.0), zuerst **Shopware 6**. Das ERP führt
die Artikel: freigegebene Artikel mit Varianten, Preisen und verfügbarem Bestand gehen in den
Shop, Bestellungen kommen als Aufträge zurück, erledigte Aufträge meldet das ERP an den Shop.
Braucht die Module [Artikel](../artikel/README.md), [Aufträge](../auftraege/README.md) und
[Lager](../lager/README.md).

> **Stand:** Shopware 6 fertig, gegen nachgebaute Antworten geprüft; der Test gegen eine echte
> Installation steht aus. PrestaShop und Shopify vorläufig (siehe „Offen“). Änderungen:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys (seit 0.49).

## Einrichten

1. In Shopware unter **Einstellungen → System → Integrationen** eine Integration anlegen
   (Administrator oder eine Rolle mit Rechten auf Produkte, Eigenschaften, Steuern, Währungen,
   Verkaufskanäle und Bestellungen) und Zugangsschlüssel und Geheimschlüssel notieren.
2. In AuVo unter **Verkauf → Shop** die Verbindung anlegen: Adresse des Shops (nur `https://`),
   beide Schlüssel, Stichtag „Bestellungen ab“ (Standard: heute). Danach „Kanäle laden“ und den
   Verkaufskanal für neue Artikel wählen.
3. „Jetzt abgleichen“: Der Abgleich liest die Produkte des Shops und ordnet sie über
   Artikelnummer (= Produktnummer in Shopware) bzw. EAN zu. Was es nur im Shop gibt, steht unter
   **Artikel im Shop → Ohne Artikel im ERP** und lässt sich einem Artikel zuordnen oder einmalig
   als Artikel (mit Varianten) übernehmen. Mit Verkaufskanal übernimmt der erste Abgleich auch
   den Kategoriebaum und die Kategorien der Produkte (siehe unten).
4. Einstellungen unter **Einstellungen → Module → Shop** (siehe unten).

## Was der Abgleich tut

Alle 15 Minuten im Worker und jederzeit per „Jetzt abgleichen“, je Verbindung nie zwei Läufe
gleichzeitig:

- **Artikel (ERP führt):** Über „Artikel im Shop anbieten“ freigegebene Artikel werden mit allen
  Varianten angelegt: Merkmale und Ausprägungen werden Eigenschaften in Shopware (fehlende
  werden angelegt), der Steuersatz kommt aus dem Artikel. Neue Artikel sind zunächst inaktiv,
  damit Bilder und Kategorien im Shop ergänzt werden können (Einstellung). Ändert sich ein
  verknüpfter Artikel im ERP, schreibt der Abgleich Name, Beschreibung, Preis und EAN; leere
  Angaben im ERP überschreiben den Shop nicht, ein archivierter Artikel wird im Shop
  abgeschaltet. Neue Varianten eines verknüpften Artikels werden ergänzt.
- **Kategorien (ERP führt):** Gepflegt wird der Baum unter der Startkategorie des
  Verkaufskanals (meist „Home“); andere Bäume (z. B. Fußzeile) bleiben unberührt. Der erste
  Abgleich übernimmt ihn aus dem Shop, ebenso die Kategorien vorgefundener Produkte. Danach
  schreibt der Abgleich, was unter **Shop → Kategorien** geändert wird: Name, Lage im Baum,
  Reihenfolge, aktiv; gelöschte Kategorien werden im Shop mit ihren Unterkategorien gelöscht
  (die Produkte bleiben). Später im Shop angelegte Kategorien bleiben stehen und erscheinen als
  „nur im Shop“ (übernehmen oder löschen). Kategorien der Artikel ordnet man unter **Artikel im
  Shop** zu (einzeln oder markiert); Varianten erben sie. Fremde Kategorien eines Produkts
  (außerhalb des Baums oder nur im Shop) bleiben. Layouts, SEO-Texte und Bilder der
  Kategorien pflegt der Shop. Löscht jemand eine geführte Kategorie direkt im Shop, legt der
  Abgleich sie wieder an.
- **Bestand:** verfügbarer Bestand (Bestand − Reservierungen aus Aufträgen und Produktion) je
  Artikel bzw. Variante, nur bei Änderungen; nicht für Artikel ohne Bestandsführung.
- **Bestellungen:** nicht stornierte ab dem Stichtag, danach nur neue und geänderte.
  - Kunde: über das Kundenkonto im Shop (auch Gäste), sonst eindeutig über die E-Mail, sonst
    neu angelegt (Firma mit Ansprechpartner oder Person, Rechnungsanschrift, USt-IdNr.).
  - Positionen: Artikel über die Zuordnung bzw. Artikelnummer, Rabatte und Gutscheine sowie
    Versandkosten als freie Positionen je Steuersatz; Shops mit Nettopreisen werden in Brutto
    umgerechnet. Die Lieferanschrift steht am Auftrag.
  - **Bestätigt** wird der Auftrag nur, wenn alles zugeordnet ist und die Summe mit dem Shop
    übereinstimmt (Einstellung); er reserviert dann den Bestand. Weicht die Summe ab, bleibt er
    Entwurf mit Hinweis. Fehlt ein Artikel oder lässt sich der Kunde nicht bestimmen, wartet die
    Bestellung unter **Bestellungen → Zu klären** („Erneut versuchen“, „Kunden zuordnen“); der
    Abgleich versucht es auch selbst wieder.
  - Wird eine übernommene Bestellung im Shop storniert, steht ein Hinweis an der Bestellung;
    den Auftrag im ERP storniert der Abgleich nicht selbst.
- **Erledigt:** Ist der Auftrag im ERP erledigt, wird die Lieferung in Shopware versandt und
  die Bestellung abgeschlossen.

## Testbestellungen entfernen

Nach Tests mit dem echten Shop lässt sich eine Bestellung mit allem, was das ERP daraus
gemacht hat, wieder entfernen. Der Befehl läuft im eigenen Terminal auf dem Server:

```bash
cd backend
uv run auvo-erp shop remove-test-order SW10023 --dry-run   # nur anzeigen
uv run auvo-erp shop remove-test-order SW10023             # entfernen
```

- Der Auftrag wird entfernt, auch wenn er bestätigt ist, mit Auftragsbestätigungen,
  Lieferscheinen und Lagerbewegungen. Der Bestand ist danach wie vor der Bestellung.
- Der Kunde wird mit seiner Shop-Zuordnung entfernt, wenn er mit dieser Bestellung neu
  angelegt wurde und sonst nichts auf ihn verweist (andere Belege, Mails, Briefe, …). Sonst
  bleibt er, und der Befehl nennt den Grund.
- Gibt es zum Auftrag eine Rechnung (auch einen Entwurf), bricht der Befehl ab: Rechnungen
  werden nie gelöscht.
- Die Auftragsnummer bleibt verbraucht. Das Audit-Log bleibt stehen und vermerkt das Entfernen.
- Die Bestellung am besten auch in Shopware löschen. Sonst holt der Abgleich sie wieder,
  sobald sie sich dort ändert.
- Bei gleicher Nummer in mehreren Shops `--connection "<Name>"` angeben, bei mehreren
  Mandanten `--tenant <kurzname>`.

## Einstellungen

| Einstellung | Standard |
| --- | --- |
| Artikel in den Shop schreiben | an |
| Neue Artikel im Shop gleich aktiv | aus |
| Kategorien in den Shop schreiben | an |
| Bestand in den Shop schreiben | an |
| Bestellungen als Aufträge übernehmen | an |
| Vollständige Bestellungen automatisch bestätigen | an |
| Erledigte Aufträge an den Shop melden | an |

Rechte: `shop.read` (Verbindungen, Bestellungen, Artikel im Shop ansehen), `shop.write`
(Verbindungen pflegen, abgleichen, zuordnen, klären).

## Datenschutz

Kunden aus Bestellungen werden Kunden im ERP wie andere auch (kein Abruf aller Shop-Kunden).
Eine Bestellung, die auf Klärung wartet, hält ihre gelesenen Daten (Anschrift, Positionen) in
`shop_orders.data`, bis sie übernommen ist; danach bleiben nur Nummer, Datum, Kundenname, Summe
und Status. Zugangsdaten verschlüsselt mit `AUVO_SECRET_KEY`, Änderungen an Verbindungen im
Audit-Log, Mandanten-RLS auf allen Tabellen.

## Installation und Tests

Modul wie alle anderen installieren (Workspace, `uv sync` an der Wurzel), dann je Mandant unter
Einstellungen → Module aktivieren.

```bash
cd backend
uv run pytest ../modules/shop/tests
```

## Für Entwickler

- **Adapter** (`clients.py` mit den gemeinsamen Typen `ProductData`, `CatalogItem`, `OrderData`,
  `OrderLine`, `ShopAddress`; je System `shopware.py`, `prestashop.py`, `shopify.py`) laufen
  synchron (httpx, `https://` Pflicht, keine Weiterleitungen) im Thread; `request` ist in Tests
  ersetzbar. Nur Adapter mit `catalog = True` legen Artikel an (`create_product`,
  `add_variant`, `update_product`).
- **Shopware:** OAuth `client_credentials` einer Integration, `Accept: application/json`
  (sonst JSON:API), bei Produkten `sw-inheritance: 1` (Varianten erben). Neu angelegt wird mit
  eigenen IDs in einer Anfrage (Produkt mit `children` und `configuratorSettings`); bei 401
  einmal neu anmelden, andere Fehler nicht wiederholen. Kategorien: Startkategorie
  `navigationCategoryId` des Verkaufskanals, Suche über `path`, Reihenfolge über
  `afterCategoryId`, Zuordnung über `categoryIds` bzw. `product/{id}/categories`. Status über
  `_action/order_delivery/{id}/state/ship` und `_action/order/{id}/state/process|complete`.
- **Testbestellungen** (`cleanup.py`, Befehl über `ctx.add_command`, als Tabelleneigentümerin):
  Reihenfolge Rechnungen prüfen (`rechnungen.public.invoices_for_order`, optional) →
  `auftraege.public.remove_order` (Lager über den Haken) → Shop-Zuordnung und Kunde über
  `core_api.delete_unused_party(…, created_since=Bestellung)` in einem Savepoint → Eintrag in
  `shop_orders`.
- **Abgleich** (`service.py`) nur über `artikel.public` (`variants_of`, `item_by_number`,
  `match_ean`, `import_item` ohne Dolibarr-ID), `auftraege.public` (`create_order`,
  `confirm_order`, `get_order`), `lager.public.stock` und `core_api` (`party_by_email`,
  `create_party`). Jede Bestellung im eigenen Savepoint; Sperre je Verbindung über
  `pg_try_advisory_xact_lock`.
- **Tabellen:** `shop_connections` (Stichtag `orders_since`, Stand `orders_watermark`,
  `last_result`), `shop_products` (Artikel ↔ Shop-Produkt; nur `item_id` = freigegeben, nur
  `external_id` = ohne Artikel; `pushed_hash`/`pushed_stock` = zuletzt geschrieben),
  `shop_customers` (Kundenkonto bzw. `mail:<adresse>` ↔ Kunde), `shop_orders` (Status
  `imported`/`review`/`skipped`), `shop_categories` (Baum je Verbindung; `managed` falsch = nur
  im Shop, `deleted_at` = im Shop noch zu löschen), `shop_product_categories` (Grundartikel ↔
  Kategorie; `shop_products.adopt_categories` = Kategorien noch aus dem Shop übernehmen).

## Offen

- Test gegen eine echte Shopware-Installation.
- PrestaShop und Shopify: Artikel und Varianten aus dem ERP anlegen und pflegen, Kombinationen
  in PrestaShop, Steuersätze je Position; beide gegen echte Shops prüfen.
- Bilder aus dem ERP in den Shop; Kategorien für PrestaShop und Shopify (Kollektionen).
- Storno im Shop auf den Auftrag übertragen (bisher Hinweis), Retouren und Gutschriften.
- Sendungsnummer beim Versand an den Shop melden.
- Mehrere Lager bzw. Lagerorte je Shop; Preise je Kundengruppe.
- Webhooks statt Abruf alle 15 Minuten.

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](../../LICENSE).
