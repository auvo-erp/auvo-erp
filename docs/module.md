# Module entwickeln

Ein Modul ist ein Python-Paket `auvo-erp-<name>` mit optionalem Frontend-Teil. Die Module von
AuVo ERP liegen im Repository unter `modules/<name>` (gemeinsame Version, Einrichtung in
[`entwicklung.md`](entwicklung.md#neues-modul-im-repository)); Module von Dritten können ein
eigenes Repository haben. Vorlage: `examples/auvo-erp-hallo` (Route, Recht, Menü, Seite, Tests,
CI für ein eigenes Repository).

## Aufbau

```
modules/<name>/             bzw. eigenes Repository auvo-erp-<name>/
  pyproject.toml            Entry Point in "auvo_erp.modules", Abhängigkeit auvo-erp-core
  src/auvo_erp_<name>/
    __init__.py             class <Name>Modul(AuvoModule): manifest, migrations, frontend, register()
    migrations/             Alembic-Zweig des Moduls (optional)
    frontend/index.tsx      export const routes: ModuleRoute[], partyCards: PartyCard[],
                            partyStats: PartyStats[], dashboardWidgets: DashboardWidget[]
                            (alle außer routes optional)
  tests/conftest.py         pytest_plugins = ["auvo_erp.testing"], Fixture module_candidates
  .github/workflows/ci.yml  nur im eigenen Repository: Kopie von examples/auvo-erp-hallo/.github/workflows/ci.yml
```

## Regeln

- **Nur über die Kern-Schnittstelle:** Python importiert aus `auvo_erp.core_api` und
  `auvo_erp.modules`, das Frontend aus `@auvo/core`. Alles andere im Kern kann sich ändern.
- **Tabellen des Kerns:** Fremdschlüssel aus Modultabellen (z. B. auf `parties.id`) sind
  erlaubt, Lesen und Schreiben nur über `core_api` (`get_party`, `search_parties` …), nie per
  SQL. Tabellen anderer Module gar nicht, auch keine Fremdschlüssel.
- **Mandanten:** Jede Tabelle erbt von `core_api.Base` und `core_api.TenantScoped` und bekommt
  in der Migration `tenant_column()` und `enable_rls()`. Eindeutigkeit immer je Mandant.
- **Tabellennamen** beginnen mit `<id>_` (z. B. `artikel_items`). Der Kern-Test „Migration
  entspricht dem Modell“ lässt sie aus; das Modul vergleicht seine Tabellen selbst mit
  `compare_metadata` (Beispiel: `tests/test_artikel.py` in auvo-erp-artikel).
- **Modellklassen** eindeutig über alle Module benennen, mit fachlichem Präfix (z. B.
  `QuoteTextBlock`, `PurchaseInvoice` statt `TextBlock`, `Invoice`): Alle Module teilen die
  Registry von `core_api.Base`, gleiche Namen machen `relationship("…")` mehrdeutig, und dann
  scheitert jede Abfrage. Seit Kern 0.28 markiert der Kern ein Modul mit einem schon
  vergebenen Klassennamen beim Start als Fehler (Einstellungen → Module, Log). Prüfen mit
  `uv run pytest tests/test_modules.py` im Kern, wenn alle Module installiert sind.
- **Rechte** mit Präfix `<id>.`, lesende auf `.read`; jede Route mit `require("<id>.…")`.
  Heikle Rechte (Stornieren, Verwaltung) mit `ctx.add_permission(..., mfa=True)`: Wer sie hat,
  braucht Zwei-Faktor.
  Braucht eine Zusatzaktion innerhalb einer Route ein Recht aus einem anderen Bereich (z. B.
  Bank speichert eine IBAN beim Kunden nur mit `parties.write`), in der Route mit
  `core_api.has_permission(auth, "parties.write")` prüfen (seit Kern 0.23; Muster gelten).
- **Globale Suche** (seit 0.65): `ctx.add_search("invoice", "Rechnungen", search,
  permission="rechnungen.read", list_path="/rechnungen", order=50)`. `async def search(session, q,
  limit)` liefert die ersten Treffer als `core_api.SearchHit` und ihre Gesamtzahl; hilfreich sind
  `core_api.like_pattern`, `exact_first`, `search_page`, `search_amount` und `party_names`. Am
  besten dieselbe Bedingung wie in der Liste nutzen: „Alle anzeigen“ öffnet `list_path?q=…`.
  Suchbegriffe nicht ins Log schreiben.
- **Belegfluss** (seit 0.75): welche Belege zusammengehören, als Leiste und Tab am Beleg.
  `ctx.add_flow_kind("invoice", load, permission="rechnungen.read", group="sales", order=40,
  step="Rechnung")` meldet eine Belegart an (Schlüssel `rechnungen.invoice`); `async def
  load(session, ids)` liefert `core_api.FlowDoc`. `ctx.add_flow_links(up=…, down=…)` nennt zu
  bekannten Belegen die, aus denen sie entstanden sind (`up`), und die daraus entstanden sind
  (`down`), beides als `(Belegart, ID)`. Führt `up` in einen anderen Bereich (`sales`,
  `purchase`, `production`), endet der Weg dort: Eine Sammelbestellung zeigt ihre Aufträge, aber
  nicht deren Rechnungen. `step` ist der Name in der Leiste, `action` liefert den nächsten
  Schritt, solange er fehlt, `expected` blendet unnötige Schritte aus, `pays` kennzeichnet
  Zahlungen. Im Frontend: `<FlowBar kind="rechnungen.invoice" id={id} />` unter dem Kopf und
  `<FlowTab … />` als Inhalt eines Tabs. Belege ohne Leserecht fehlen.
- **Schriftverkehr** (seit 0.76): `ctx.add_correspondence("mails", fn, permission="…")` ergänzt die
  Liste in der Kundenakte; `async def fn(session, auth, party_id, scope)` liefert die neuesten
  `scope.limit` Schriftstücke als `core_api.CorrespondenceItem` (mit `path` als Link; dieselbe
  `message_id` erscheint nur einmal).
- **Belege eines Kunden** (seit 0.76): `ctx.add_party_documents("invoices", fn, permission="…")`;
  `async def fn(session, party_id)` liefert `core_api.PartyDocument`, mit `file_id` bei fertigem
  PDF. Der Posteingang bietet sie als Anhang an. `core_api.party_documents` liest sie mit den
  Rechten des Benutzers, `core_api.flow_docs` lädt einzelne Belege aus dem Belegfluss.
- **Offene Enden** (seit 0.75): `ctx.add_open_end("draft", "Rechnung liegt seit über einer Woche
  als Entwurf", fn, kind="rechnungen.invoice", permission="rechnungen.read")`; `async def
  fn(session, scope)` liefert die ältesten Belege und ihre Gesamtzahl. `scope.since` gilt für das
  Widget „Offene Enden“, `scope.ids` für die Hinweise am Beleg, `scope.skip` nennt mit „Passt so“
  ausgeblendete Belege (seit 0.78). `scope.filter(stmt, Modell.id, tag)` wendet alle drei an.
  „Passt so“ braucht das Recht `write`, ohne Angabe das Schreibrecht zu `permission`.
- **Menü** (seit Kern 0.31): `ctx.add_menu_item("Rechnungen", "/rechnungen", icon="invoice",
  order=320, permission="rechnungen.read", group="verkauf")`. Hauptbereiche (seit Kern 0.59
  als Symbolleiste ganz links, das Untermenü daneben zeigt die Seiten des aktiven Bereichs): `stammdaten`, `einkauf`,
  `produktion`, `warenwirtschaft` (früher `lager`, gilt weiter), `verkauf`, `finanzen`,
  `system` (Einstellungen, auch Werkzeuge wie Importe) und `weitere` (Standard, auch für
  unbekannte Schlüssel). Bereiche ohne Einträge sind ausgeblendet. `order` sortiert innerhalb
  des Bereichs. Mehrere Einträge eines Moduls dürfen ineinander liegen (`/artikel` und
  `/artikel/leistungen`): markiert wird der mit dem längsten passenden Pfad. Unterpunkte (seit
  Kern 0.39) mit `parent="/artikel"`: Sie stehen eingerückt unter dem Hauptpunkt und klappen auf,
  sobald er oder ein Unterpunkt aktiv ist; fehlt der Hauptpunkt (z. B. ohne Recht), steht der
  Eintrag normal im Bereich. Unterseiten eines Moduls lieber als Unterpunkte statt als Tabs.
  Eine Zahl neben dem Eintrag, z. B. fällige Aufgaben, liefert `count=fn` (seit 0.68,
  `async def fn(session) -> int`); die Summe steht am Symbol des Bereichs. Die Oberfläche fragt alle
  5 Minuten neu; nach einer Änderung lädt das Modul sie mit
  `invalidateQueries({ queryKey: ["menuCounts"] })`.
  Icons: `activity`, `bank`, `book`, `calendar`, `chart`, `check`, `document`, `grid`, `hand`,
  `inbox`, `invoice`, `purchase`, `shop`, `sliders`, `stock`, `swap`, `tag`, `truck`, `users`
  (`frontend/src/components/icons.ts`, unbekannte zeigen ein Puzzle-Teil). Jeder Benutzer kann
  Einträge als Favoriten anheften; das braucht im Modul nichts.
- **Kundendaten** aus `core_api.get_party()`: neben Name, Adressen und Ansprechpartnern auch
  `vat_id`, `payment_terms_days`, `invoice_format` (`standard` = Einstellung der Rechnungen, `pdf`, `zugferd`, `xrechnung`),
  `leitweg_id` und seit 0.21 `skonto_percent`/`skonto_days` (beide `None` = kein eigener
  Skonto, dann gilt der Standard des Moduls), seit 0.25 `invoice_email` (Adresse für
  Rechnungen und Mahnungen; gesetzt geht der Versand nur dorthin, sonst an Ansprechpartner bzw.
  `email`).
- **Nummern** nur über `ctx.add_number_range("rechnung", "Rechnungen", "R{jahr}{nr:05}")` und
  `core_api.issue_number(session, "<id>.rechnung")` (lückenlos, Rollback gibt die Nummer zurück).
- **Dateien** mit `core_api.save_file` (Zweck „document“), **Mails** mit
  `core_api.enqueue_mail(..., attachments=[file_id])`, **Protokoll** mit `audited()` für eigene
  Modelle und `record_event()` für fachliche Ereignisse (z. B. Festschreiben).

## Belege (PDF aus Vorlagen)

Belegart anmelden und erzeugen:

```python
ctx.add_document_kind(
    "rechnung", "Rechnung",
    variables={"object_ref": "Rechnungsnummer", "object_total_ttc_locale": "Gesamtbetrag"},
    rows={"lines": {"line_qty": "Menge", "line_fulldesc": "Beschreibung"}},
    default_template=vorlage_rechnung,  # Funktion, die die .odt im Code erzeugt (oder Path)
)

pdf = await core_api.render_document(
    session, settings, kind="rechnungen.rechnung", party_id=…, user_id=auth.user_id,
    values={"object_ref": nummer, "object_total_ttc_locale": core_api.format_money(summe)},
    rows={"lines": [{"line_qty": core_api.format_number(m), …}]},
    payment=(summe, nummer),  # GiroCode
)
```

Platzhalter heißen wie in Dolibarr (`object_*`, `line_*`, `…_locale` = deutsch formatiert).
Firmendaten (`mycompany_*`, `object_bank_*`), Kunde (`company_*`, `contact_*`) und
Bearbeiter (`myuser_*`) füllt der Kern. Werte gibt das Modul fertig formatiert als Text.
Kleinunternehmer prüfen mit `(await core_api.company(session)).small_business`. `CompanyInfo`
enthält seit 0.27 auch Telefon, Website, Geschäftsführung, Handelsregister und Bankname (z. B.
für die E-Rechnung).

### Belege mit Positionen (Angebote, Aufträge, Rechnungen)

Gemeinsame Rechenregeln (brutto, Rabatt je Position und gesamt, Steuer je Satz herausgerechnet,
Kleinunternehmer ohne Steuer), Zeilen für die Vorlage und eine mitgelieferte Vorlage:

```python
totals = core_api.compute_totals(order.lines, order.discount_percent, small_business=sb)
# seit 0.96 auch tax_case=order.tax_case, siehe unten
values, rows = core_api.line_values(order.lines, order.discount_percent, small_business=sb)
# rows: "lines", "summary", "vats"; values: object_total_ttc_locale …
ctx.add_document_kind(
    "bestaetigung", "Auftragsbestätigung",
    variables={"object_ref": "Auftragsnummer", …} | core_api.LINE_VARIABLES,
    rows=core_api.LINE_ROWS,
    default_template=lambda: core_api.line_document_template(
        "Auftragsbestätigung", [("Auftrag Nr.:", "{object_ref}"), ("Datum:", "{object_date}")]
    ),  # prices=False: ohne Preise und Summen (Lieferschein); recipient=(…): eigene Anschrift;
        # after_sums=("{object_payment_note}",): Absätze nach den Summen; girocode=True: EPC-QR
)
```

Positionen eines Moduls brauchen die Felder `kind` (`core_api.LINE_KINDS`), `item_number`,
`name`, `description`, `quantity`, `unit`, `unit_price_gross`, `discount_percent`, `tax_rate`.
Im Frontend: `LinesEditor` (mit eigener Artikelsuche `itemSearch`), `LineTotals`,
`previewTotals` (gleiche Regeln für die Vorschau), `linesPayload`, `lineRowFromLine` und
Zahlenhilfen (`formatMoney`, `formatSignedMoney`, `toInput`, `fromInput`) aus `@auvo/core`.

Belege ohne Positionen, aber mit einer eigenen Tabelle (z. B. Mahnung mit offenen Rechnungen):

```python
core_api.table_document_template(
    "{object_title} Nr. {object_ref}", [("Datum:", "{object_date}")],
    [core_api.TableColumn("Rechnung", "{item_ref}", "4cm"),
     core_api.TableColumn("Offen", "{item_open}", "3cm", right=True)],
    row="items", totals=[("Gesamt", "{object_total}")], after_table=("{object_payment_term}",),
)  # Zeilen der Belegart: rows={"items": {"item_ref": "…", "item_open": "…"}}
```

Negative Mengen oder Preise (Storno, Gutschrift) rechnen nach denselben Regeln, gerundet wird
symmetrisch (−0,125 → −0,13). Ein Storno spiegelt die Mengen des Originals; Summen, Steuer und
Rabatt werden dann genau negativ.

**Belege ohne Umsatzsteuer (seit 0.96):** Der Beleg trägt `tax_case` (`core_api.TaxCase`: `eu`, `export`,
`reverse`, `exempt`) und bei `exempt` `tax_reason`, die Position `is_service` (Leistung statt Ware).
Einzelpreise bleiben brutto mit ihrem Satz gespeichert; mit `tax_case=…` rechnen `compute_totals` und
`line_values` netto (`core_api.net_price`), und `vat_groups` trennt bei `core_api.BY_SUPPLY` Waren und
Leistungen. `core_api.tax_case_note(…)` liefert den Pflichttext für den Platzhalter `mycompany_vat_note`,
`core_api.tax_case_errors(…)` die fehlenden Pflichtangaben vor dem Festschreiben. Kleinunternehmer haben
keinen Steuerfall. Seit 0.98 zeigt `TaxCaseCard` die letzte Prüfung der USt-IdNr. aus `vat_check` von
`/api/parties/{id}`; Module lösen selbst keine Prüfung aus. In der Oberfläche: `TaxCaseCard`, `untaxedMode` und `untaxed` am `LinesEditor`.

## Eigene Felder und Bilder

```python
ctx.add_field_entity("item", "Artikel")      # Objekt "artikel.item" unter Einstellungen → Eigene Felder

# Tabelle mit Spalte custom (JSONB, Standard {}); beim Anlegen/Ändern:
item.custom = await core_api.check_custom_fields(
    session, "artikel.item", data.custom, item.custom, creating=False
)  # Fehler kommen als 422 an body.custom.<schlüssel>
keys = await core_api.searchable_custom_fields(session, "artikel.item")  # für die Suche

if core_api.image_type(data) is None: ...    # nur PNG und JPEG
f = await core_api.save_file(session, settings, filename=…, data=data, purpose="image")
await core_api.delete_file(session, alte_id)  # ersetzte Bilder (nie festgeschriebene Belege)
```

Im Frontend: `useFieldDefinitions("artikel.item")`, `CustomFieldCards`, `customPayload` und
`formatCustomValue` aus `@auvo/core` (wie im Kundenformular des Kerns).

## Import aus Altsystemen (seit Kern 0.17)

Kunden legen Module sonst nur mit `create_party` an (siehe unten); für Importmodule (z. B.
Dolibarr) gibt es:

```python
# Startwert und Format des Kundenkreises hinter die alten Nummern legen (vor dem Import,
# nur solange noch keine Nummer vergeben ist; danach nie rückwärts)
await core_api.reserve_numbers(session, "party", 75, number_format="{nr:06}")

await core_api.ensure_field_definition(  # legt das Feld nur an, wenn es fehlt
    session, entity="party", key="lieferantennummer", label="Lieferantennummer",
    field_type="text",
)
res = await core_api.import_party(        # erkannt an dolibarr_id, wiederholbar
    session,
    dolibarr_id=11,
    data={"kind": "company", "number": "000001", "company_name": "…", "addresses": [...],
          "custom": {...}},                # Felder wie POST /api/parties
    contacts=[{"dolibarr_id": 7, "last_name": "…"}],
    archived=False,
    bank_accounts=[{"iban": "DE02…", "bic": "…", "holder": "…"}],  # seit 0.22, an der IBAN erkannt
)
res.created, res.changed, res.warnings   # neu? geändert? Hinweise (z. B. ungültige IBAN ausgelassen)
ids = await core_api.dolibarr_party_ids(session)  # {dolibarr_id: party_id}
```

Abgelehnte Datensätze werfen `core_api.ImportRejected` mit deutschen Gründen in `messages`
(Pydantic-Fehler eigener Schemas übersetzt `core_api.german_errors`).
Ein Probelauf ist derselbe Lauf mit `rollback()` statt `commit()`.

## Import aus CSV und Excel (seit 0.92)

Einstellungen → Import liest die Datei, ordnet Spalten zu, führt den Probelauf aus und schreibt den Bericht.
Ein Modul meldet nur seine Angaben und die Übernahme einer Zeile an:

```python
ctx.add_import(
    "item", "Artikel und Leistungen", columns=item_columns, run=run_items,
    permission="artikel.write",            # zusätzlich zu „Daten importieren“ (system.import)
    options=(core_api.ImportOption("price", "Preise sind", {"gross": "brutto", "net": "netto"},
                                   "gross"),),      # Auswahl für die ganze Datei
)

async def item_columns(session):
    return [
        core_api.ImportColumn("number", "Nummer", aliases=("Artikelnummer",)),
        core_api.ImportColumn("price", "Preis", "decimal"),
        core_api.ImportColumn("unit", "Einheit", "choice", choices={"C62": ("Stück", "Stk")}),
        *await core_api.import_custom_columns(session, "artikel.item"),   # eigene Felder
    ]

async def run_items(run):                  # run.session, run.options, run.update, run.released
    for row in run.rows:
        async def work():
            ...                            # row.values["price"] ist schon Decimal
            return core_api.ImportOutcome("created", messages=["Hinweis"], ref=item.number)
        await run.save(row, work, ref=row.values.get("number", ""), name=row.values.get("name", ""))
```

- Typen: `text`, `longtext`, `decimal`, `integer`, `boolean`, `date`, `datetime`, `choice`, `list`.
  Unlesbare Werte stehen in `row.errors`, `run.save` lehnt solche Zeilen ab. `row.values` enthält nur
  zugeordnete und gefüllte Spalten.
- Nie `commit` oder `rollback`: `run.save` nutzt je Zeile einen Savepoint, die Route entscheidet
  zwischen Probelauf und Übernahme. Ablehnen mit `core_api.ImportRejected([...])`.
- Vorhandenes nur bei `run.update` ändern, leere Zellen nie als „löschen“ verstehen. Mögliche Dubletten
  mit `ImportOutcome("skipped", release=True)` melden; freigegebene Zeilen stehen in `run.released`.
- Zeilen mit eigener Nummer zuerst übernehmen, dann `core_api.continue_numbers(session, kreis,
  uebernommene, alle)` rufen, erst danach Nummern aus dem Kreis vergeben.
- `repeat=True` (seit 0.93) erlaubt mehrere Spalten für eine Angabe, der Wert ist dann
  `{Überschrift: Wert}` (z. B. Merkmale von Varianten). In der Mustertabelle stehen dafür die
  `aliases` als Überschriften.
- Jede Bezeichnung einer Spalte muss sich selbst erkennen (Mustertabelle) und eindeutig sein.
- Dateien, deren Überschriften nicht in der ersten Zeile stehen (seit 0.99): `core_api.read_rows(content)`
  gibt alle gefüllten Zeilen mit Zeilennummer zurück, `TableError` hat einen deutschen Text. Rechnet spürbar,
  also in `asyncio.to_thread` rufen. Dazu `parse_decimal(text, point)`, `point_is_decimal(werte)` und
  `normalize_heading(text)`. Beispiel: `modules/bank/src/auvo_erp_bank/tabular.py`.

## Partner erkennen und anlegen (seit Kern 0.30)

Für Module, die Angaben aus Belegen lesen (z. B. Lieferant einer eingelesenen Rechnung):

```python
hits = await core_api.find_parties(
    session, vat_id="DE…", tax_number="12/345/67890", iban="DE02…", name="Muster GmbH",
    emails=["rechnung@muster.example"],  # seit 0.54: Domain, ohne Freemailer (core_api.mail_domain)
    role="supplier",                     # optional
)
# [PartyMatch(party=PartyInfo, by="vat_id"|"tax_number"|"iban"|"email"|"name")]: die erste
# Angabe mit Treffern entscheidet (in dieser Reihenfolge); mehr als ein Treffer = nicht
# eindeutig, nachfragen

res = await core_api.create_party(       # legt immer neu an, ohne Commit
    session,
    data={"kind": "company", "company_name": "…", "is_customer": False, "is_supplier": True,
          "vat_id": "…", "addresses": [...]},     # Felder wie POST /api/parties
    contacts=[{"last_name": "…"}],
    bank_accounts=[{"iban": "DE02…"}],   # ungültige ausgelassen, Hinweis in res.warnings
)
```

`create_party` prüft wie die API (`ImportRejected` mit deutschen Gründen), vergibt die Nummer
(Lieferanten aus „supplier“) und schreibt das Audit-Log. Ob es den Partner schon gibt, prüft
das Modul vorher mit `find_parties`; das Recht dafür (`parties.write`) prüft es in seiner
Route mit `core_api.has_permission`.

## Partner über E-Mail erkennen und Geheimnisse speichern (seit 0.46)

```python
hits = await core_api.party_by_email(session, "anna@example.com")
# [EmailPartyMatch(party=PartyInfo, contact_id, by)] – by: "party_email" | "invoice_email" |
# "contact_email"; leer = kein Treffer (archivierte zählen nicht)

encrypted = core_api.encrypt_text(settings, "mein-zweck", secret)
plain = core_api.decrypt_text(settings, "mein-zweck", encrypted)
```

`party_by_email` ist für Mail-Module gedacht (Absender einer empfangenen Mail zuordnen).
`encrypt_text`/`decrypt_text` verschlüsseln mit einem je Zweck abgeleiteten Schlüssel aus
`AUVO_SECRET_KEY` — für Geheimnisse je Benutzer oder Datensatz (z. B. Postfach-Passwort); ein
Modul gibt so einen Wert nie an die Oberfläche zurück.

## Bankverbindungen der Kunden (seit Kern 0.22)

```python
info = await core_api.get_party(session, party_id)
info.bank_accounts                       # (BankAccountInfo(id, iban, bic, holder), …)
await core_api.parties_by_iban(session, "DE02 1203 …")   # Kunden mit dieser IBAN (meist einer)
acc, created = await core_api.add_party_bank_account(session, party_id, iban, holder="…")
core_api.normalize_iban(x), core_api.iban_valid(x), core_api.format_iban(x)
```

`add_party_bank_account` legt nichts doppelt an, committet nicht und wirft `ValueError` mit
deutscher Meldung (ungültige IBAN/BIC, unbekannter Kunde). Das Audit-Log schreibt der Kern.

## Installieren und je Mandant aktivieren (seit Kern 0.19)

Installiert wird ein Modul auf dem Server: `auvo-erp modules install <paket oder pfad>` lädt
das Paket, prüft Manifest, Kern-Version und Abhängigkeiten (sonst wird es wieder entfernt),
migriert und kopiert die Frontend-Teile; danach die API neu starten. `auvo-erp modules
uninstall <id>` geht nur, wenn kein Mandant das Modul nutzt und kein installiertes Modul davon
abhängt; Tabellen und Daten bleiben.

Aktiv ist ein Modul je Mandant (Einstellungen → Module, `auvo-erp modules activate <id> --tenant
<kurzname>`). Neu installierte Module sind nirgends aktiv. In einem Mandanten ohne das Modul
antworten seine Routen mit 404 (das erledigt `ctx.add_router`), Menü, Rechte im
Rollen-Editor, Nummernkreise, Belegarten und Objekte für eigene Felder sind ausgeblendet,
Seiten zeigen „Modul nicht aktiv“. Abhängigkeiten werden mit ein- bzw. ausgeschaltet (nach
Rückfrage). Das Modul selbst muss dafür nichts tun. In Tests aktiviert `make_app` (und damit
`api`/`anon`) alle geladenen Module in allen Test-Mandanten; zum Prüfen des Gegenteils
`POST /api/modules/<id>/deactivate` mit `{"confirm": true}`.

Haken, die ein Modul bei einem anderen anmeldet (z. B. E-Rechnung beim Festschreiben in
Rechnungen), sind global; sie dürfen nur greifen, wo das anmeldende Modul aktiv ist. Das prüft
`await core_api.module_active(session, "<id>")` (seit 0.27) im Mandanten der Sitzung.

## Aufräumen nach Fristen (seit Kern 0.24)

Module, die Daten mit Aufbewahrungsfrist halten, melden einen Löschlauf an. `auvo-erp purge`
(täglicher Timer) ruft ihn für jeden Mandanten auf, auch wo das Modul abgeschaltet ist (die
Daten liegen dort weiter), als Tabelleneigentümerin und jeden in eigener Transaktion; ein Fehler
betrifft nur diesen Lauf. Gelöschte Mengen landen im Audit-Log (`purge`).

```python
async def purge(session, settings) -> int:          # Sitzung ist an den Mandanten gebunden
    conf = await core_api.module_settings(session, settings, MeineEinstellungen)
    cutoff = core_api.retention_cutoff(conf.retention_years)   # 1.1. von (Jahr − Frist)
    ids = (await session.scalars(delete(X).where(X.datum < cutoff).returning(X.id))).all()
    return len(ids)

ctx.add_purge("belege", "Belege", purge)              # Schlüssel <id>.belege
```

Fristen sind Einstellungen des Moduls (mit gesetzlichem Minimum als `ge=`), keine Konstanten;
sie beginnen mit dem Ende des Kalenderjahres. Nicht committen: das macht der Kern (beim
Probelauf `auvo-erp purge --dry-run` rollt er zurück und meldet nur die Anzahl).

## Datenschutz: Auskunft und Löschung (seit 0.70)

Jedes Modul, das etwas zu einem Kunden speichert, meldet es an. Auskunft, Vorschau und Löschung
arbeiten mit denselben Einträgen, auch wo das Modul abgeschaltet ist.

```python
async def collect(session, party_id) -> list[core_api.PrivacyItem]:
    return [
        core_api.PrivacyItem(
            x.id, f"Beleg {x.number}", x.day,
            retention="document",              # siehe unten; Entwürfe: "none"
            fields={"Betreff": x.subject},     # für die Auskunft, leere Werte entfallen
            files=(core_api.PrivacyFile(x.file_id, x.filename),),
            entity_type="belege.x",            # Protokoll dieses Eintrags wird mit bereinigt
            blocker="noch offen" if x.open else None,
        )
        for x in ...
    ]

async def erase(session, party_id, items) -> None: ...   # nur die freigegebenen, samt Dateien
async def detach(session, party_id) -> None: ...         # Zuordnungen lösen (optional)

ctx.add_privacy("belege", "Belege", collect, erase=erase, detach=detach, order=50)
```

`retention`: `none` wird gelöscht; `document` (Buchungsbeleg) und `letter` (Geschäftsbrief) bleiben
bis zum Ende der Frist; `offer` (Angebot ohne Auftrag) entscheidet, wer löscht; `correspondence`
bleibt nur, wenn sonst etwas bleiben muss; `attached` hängt am Kunden und geht oder bleibt mit ihm.
Relationen für `collect` vorab laden (`selectinload`), sonst scheitert der Zugriff.

Seit 0.71: `activity=(Beleg.party_id, Beleg.datum)` bei `add_privacy` lässt das Aufräumen alte
Belege und Kontakte finden. Verkettete Belege laufen gemeinsam ab: `counts_from` am Eintrag, z. B.
aus `core_api.linked_days(tage, verknuepfungen)`. `ctx.add_privacy_hold("anlagen", fn)` verlängert
Fristen von Einträgen anderer Module, `ctx.add_processing(name, titel, purpose=…, persons=…,
data=…, legal=…, recipients=…, retention=…)` meldet eine Tätigkeit fürs Verarbeitungsverzeichnis
(`{document}`, `{letter}` und `{contact}` werden durch die Jahre ersetzt).

Neue Objekte mit der `party_id` eines gesperrten Kunden lehnt der Kern beim Schreiben ab (409).
Modelle, die davon ausgenommen sein müssen, setzen `allow_locked_party = True`.

## Befehle für die Kommandozeile (seit Kern 0.52)

Wartungsaufgaben, die bewusst nicht in der Oberfläche stehen (z. B. Testdaten entfernen),
meldet ein Modul als Befehl an. Er läuft als `auvo-erp <modul> <name>` in genau einem
Mandanten (`--tenant`, Standard „standard“) und nur, wo das Modul aktiv ist.

```python
def configure(parser):                                # argparse, eigene Argumente
    parser.add_argument("number")
    parser.add_argument("--dry-run", action="store_true")

async def entfernen(session, settings, args) -> None:  # Sitzung ist an den Mandanten gebunden
    if ...:
        raise core_api.CommandError("geht nicht")     # Meldung ohne Stacktrace, Rückgabe 1
    print("entfernt")

ctx.add_command("remove-test-order", "Testbestellung entfernen", entfernen,
                configure=configure, owner=True)     # auvo-erp shop remove-test-order …
```

Nicht committen: Das macht der Kern, bei `args.dry_run` rollt er zurück. `owner=True` verbindet
als Tabelleneigentümerin, z. B. weil gesperrte Tabellen betroffen sind (Lagerbewegungen). Das
Audit-Log zeigt die Kommandozeile als Akteur.

## Hintergrundaufgaben (seit Kern 0.29)

Aufgaben, die regelmäßig ohne Benutzer laufen (Postfach abholen, Warteschlange abarbeiten),
meldet ein Modul beim Kern an. Der Worker-Dienst (`auvo-erp worker`) ruft sie in jedem
Mandanten auf, in dem das Modul aktiv ist, sobald seit dem letzten Start der Abstand vergangen
ist (auch über einen Neustart hinweg).

```python
async def postfach(session, settings) -> int | None:  # Sitzung ist an den Mandanten gebunden
    conf = await core_api.module_settings(session, settings, MeineEinstellungen)
    ...                                               # z. B. Mails abholen, Entwürfe anlegen
    await session.commit()                            # darf selbst festschreiben (vor dem
    ...                                               # Verschieben auf dem Server)
    return anzahl                                     # erscheint unter Einstellungen → Module

ctx.add_job("postfach", "Postfach abholen", postfach, every=timedelta(minutes=5),
            timeout=timedelta(minutes=5))             # Schlüssel <id>.postfach
```

- Abstand mindestens eine Minute; der Worker prüft alle `AUVO_JOB_POLL_SECONDS` (30 s).
- Eine Sperre je Mandant und Aufgabe verhindert doppelte Läufe. Fehler und Zeitlimit betreffen
  nur den Lauf; sie stehen im Log und unter Einstellungen → Module → Einstellungen des Moduls.
- Den Stand des letzten Laufs liest das Modul mit `core_api.job_status(session, "<id>.<name>")`
  (z. B. „Postfach zuletzt abgeholt“).
- Der Worker lädt Code nicht neu: nach Änderungen am Modul `systemctl --user restart
  auvo-erp-worker`.

## Vorgänge im Kundenportal (seit 0.85)

Kunden öffnen einen Vorgang über einen Link, ohne Anmeldung. Das Modul `portal` kümmert sich um Links,
Zugang und Seite; ein anderes Modul liefert nur den Inhalt und nimmt die Antwort an:

```python
from auvo_erp_portal import public as portal      # optional: vorher find_spec prüfen

portal.register_kind("beispiel.vorgang", Handler())   # in register(); vorn die eigene Modul-ID
url = await portal.create_link(session, settings, kind="beispiel.vorgang", target_id=vorgang.id,
                               party_id=vorgang.party_id, sent_to="kunde@example.com")
```

- `Handler` erfüllt `portal.PortalHandler`: `load` (Titel, Text, Dateien, Knöpfe), `read_file` und
  `answer`. `answer` läuft ohne Anmeldung: Zeile sperren, Stand neu prüfen, bei Bedarf `ValueError`
  mit einer Meldung für den Kunden. Nicht committen, das macht das Portal.
- `load` und `read_file` geben nur heraus, was für den Kunden bestimmt ist, nie den ganzen Datensatz.
- Vorher `portal.available(...)` fragen: Modul aktiv und Adresse eingerichtet?
- Seit 0.86 für Verträge: Positionen, Gesamtpreis, Hinweise und Rechtstexte am `PortalItem`. Ein Knopf
  mit `summary=True` wiederholt die Übersicht direkt darüber und fehlt, solange
  `portal.consumer_gaps(...)` etwas meldet. `checks` sind Häkchen, die der Kunde setzen muss.
  `contract` macht den Vorgang widerrufbar; mit der freiwilligen Methode `find(session, reference)`
  findet ihn das Portal auch nach seiner Nummer.
- Seit 0.89 `shipping` am `PortalItem`: Sendungen (`PortalShipping`) mit Text, Sendungsnummer und
  Adresse zur Verfolgung (https).
- Seit 0.87 für die Übersicht: Die freiwillige Methode `overview(session, party_ids, *,
  target_id=None)` liefert Zeilen als `PortalEntry`. Sie entscheidet auch, was ein angemeldeter Kunde
  öffnen darf, also keine Entwürfe melden. `answer` bekommt dann in `email` seine geprüfte Adresse.
- Wird ein Vorgang zurückgezogen: `revoke_links`; wird er gelöscht: `delete_links`.

Das Portal läuft als eigener Prozess (`auvo_erp.portal`). Dort gibt es nur Routen, die ein Modul mit
`ctx.add_portal_router(router)` anmeldet, in der API des ERP fehlen sie. Sie haben keinen Benutzer;
den Mandanten bindet `core_api.portal_session`. Außer dem Modul `portal` sollte das keines brauchen.

## Einstellungen (seit Kern 0.20)

Einstellungen je Mandant beschreibt das Modul als Pydantic-Modell; der Kern speichert sie
(`module_settings`), prüft sie mit dem Modell, zeigt ein Formular unter Einstellungen → Module →
Einstellungen und protokolliert Änderungen. Beispiel: `examples/auvo-erp-hallo`.

```python
class LagerEinstellungen(BaseModel):
    name: str = Field("Hauptlager", title="Name des Lagers", max_length=50)
    plaetze: int = Field(10, title="Lagerplätze", ge=1)
    modus: Literal["fifo", "lifo"] = Field(
        "fifo", title="Verfahren", json_schema_extra={"labels": {"fifo": "Zuerst rein, zuerst raus"}}
    )
    passwort: SecretStr | None = Field(None, title="Passwort des Lieferportals")

ctx.add_settings(LagerEinstellungen)            # optional page="lager/einstellungen"
s = await core_api.module_settings(session, request.app.state.settings, LagerEinstellungen)
```

- Jedes Feld braucht einen Standardwert (auch `None`); ohne gespeicherten Wert gilt er.
- Typen: `str` (mehrzeilig mit `json_schema_extra={"multiline": True}`), `int`, `Decimal`,
  `bool`, `Literal[...]` (Auswahl) und `SecretStr`, jeweils auch `| None`. Andere Typen lehnt
  `add_settings` beim Start ab. Prüfregeln (`ge`, `max_length`, Validatoren) wirken beim
  Speichern; Fehler erscheinen am Feld.
- `SecretStr` wird mit `AUVO_SECRET_KEY` verschlüsselt, nie an die Oberfläche zurückgegeben
  und im Protokoll nur als „gesetzt“/„nicht gesetzt“ geführt. Geht es an eine einstellbare
  Adresse, gehört `json_schema_extra={"sent_to": ["server", "port"]}` dazu (seit 0.78.1): Ändert
  sich eine dieser Einstellungen, muss das Geheimnis neu eingegeben werden.
- Werte, die nach einem Update des Modells nicht mehr gültig sind, fallen beim Lesen auf den
  Standard zurück. Felder deshalb nicht umdeuten, sondern neue Schlüssel nehmen.
- Bearbeiten braucht `system.modules.manage`. Einstellungen, die Fachanwender pflegen sollen,
  gehören auf eine eigene Seite des Moduls (`page=`, mit eigenem Recht und eigener Tabelle).

## Migrationen

Die erste Migration eines Moduls trägt `branch_labels = ("<id>",)`, `down_revision = None` und
`depends_on` mit der Kern-Revision, deren Tabellen sie braucht (z. B. `"0015_dateizweck_beleg"`).
Revisions-IDs mit Modulpräfix (`r001_rechnungen`), damit sie nicht mit dem Kern kollidieren.
Ausführen immer mit `auvo-erp migrate` (Kern und alle installierten Module); `alembic` allein
kennt die Modulzweige nicht. Abgeschaltete Module werden mit migriert, ihre Daten bleiben.
Fehlt ein Modulpaket (entfernt oder versehentlich durch `uv sync`), legt `migrate` seinen
Migrationsstand beiseite (Tabelle `module_installs`) und bei der Neuinstallation zurück.

## Module zusammenlegen (seit Kern 0.36)

Ein Modul kann andere ersetzen, z. B. Rechnungen die E-Rechnung. Im Manifest:

```python
manifest = ModuleManifest(
    id="eingangsrechnungen",
    ...,
    replaces=["rechnungsimport"],
    # Rechte bleiben fein: "rechnungsimport.read" → "eingangsrechnungen.import.read"
    # (Standard "<neu>.<alt>"); auch Muster wie "rechnungsimport.*"
    replace_permissions={"rechnungsimport": "eingangsrechnungen.import"},
    # Nummernkreise, Belegarten, Feldobjekte, Aufgaben, Widgets (Standard "<neu>.<x>")
    replace_keys={"rechnungsimport.postfach": "eingangsrechnungen.import_postfach"},
    # Einstellungen: "<alt>.<schlüssel>" → Schlüssel im neuen Modul (Standard gleicher Name)
    replace_settings={"rechnungsimport.imap_password": "import_imap_password"},
    # Favoriten in der Sidebar: Anfang des Pfads
    replace_paths={"/rechnungsimport": "/eingangsrechnungen/import"},
)
```

`auvo-erp migrate` legt den Migrationsstand des alten Moduls beiseite, führt die Migrationen
aus und zieht danach einmalig je Mandant um: Freischaltung (aktiv, wenn eines der Module aktiv
war), Einstellungen (Geheimnisse unverändert; bei gleichem Schlüssel gilt das neue Modul), Rechte
in Rollen, Aufgaben (letzter Lauf), Nummernkreise mit Zählerstand, Belegarten mit Vorlagen,
Objekte eigener Felder, Widgets und Favoriten; dazu ein Eintrag `module.replace` im Audit-Log
(ohne Werte). Ist ein Ziel schon vergeben (z. B. ein Nummernkreis), bricht `migrate` ab und
ändert nichts. `module_installs.replaced_by` merkt sich den Umzug. Ist das alte Paket noch
installiert, lädt der Kern es nicht („Ersetzt durch …“); Abhängigkeiten anderer Module vom
alten Modul erfüllt das neue.

Die Tabellen übernimmt das neue Modul in einer eigenen Migration mit `adopt_table` (benennt
Tabelle, Constraints, Indizes, Sequenzen und Trigger um; RLS, Daten und Fremdschlüssel bleiben):

```python
from auvo_erp.migration_utils import adopt_table, enable_rls

def upgrade() -> None:
    if not adopt_table("rechnungsimport_documents", "eingangsrechnungen_import_documents"):
        op.create_table("eingangsrechnungen_import_documents", ...)  # Neuinstallation
        enable_rls("eingangsrechnungen_import_documents")
```

Vorher muss das alte Modul auf seinem letzten Stand migriert sein. Objekte behalten ihren
`entity_type` im Audit-Log (z. B. `rechnungsimport.document`), damit der Verlauf alter
Datensätze sichtbar bleibt. Schnittstellen (`public.py`) des alten Moduls, die andere Module
nutzen, gibt das neue Modul weiter oder die Nutzer stellen um. Das alte Modul wird danach
entfernt.

## Frontend

`frontend/index.tsx` exportiert `routes` mit Pfaden unter der Modul-ID (`"rechnungen"`,
`"rechnungen/:id"`); andere Pfade ignoriert der Kern. Seiten per `load: () => import(...)`
nachladen. Karten für die Seite „Mein Konto“ (seit 0.46) liefert `accountCards` wie die
`partyCards` unten — die Komponente holt ihre Daten selbst und sieht immer nur den eigenen
Benutzer. `auvo-erp modules frontend` kopiert die Ordner aller installierten Module nach
`frontend/src/modules/<id>/` (nicht versioniert); Vite baut sie mit ein, oxlint und
TypeScript prüfen sie wie Kerncode. Danach im Betrieb `npm run build`.

Mehrere Seiten eines Bereichs als Tabs: `<PageTabs label="Rechnungen" tabs={[{ to:
"/rechnungen", label: "Offen", permission: "rechnungen.read" }, …]} />` oben auf jeder
dieser Seiten (Tabs sind Links, jeder mit eigener Adresse; ohne Recht ausgeblendet). Knöpfe
in einer Zeile mit Feldern in `<FieldAction>` setzen (Zeile mit `items-start`).

Karten in der Kundenakte (seit Kern 0.22), z. B. „Rechnungen“ beim Kunden:

```tsx
import type { PartyCard } from "@auvo/core";

export const partyCards: PartyCard[] = [
  {
    key: "rechnungen",
    permission: "rechnungen.read",       // ohne Recht keine Karte
    order: 10,                           // kleiner = weiter oben (Standard 100)
    load: () => import("./PartyInvoices").then((m) => m.PartyInvoices),
  },
];
```

Die Komponente bekommt `partyId` und lädt ihre Daten selbst (eigene Route des Moduls,
z. B. `GET /api/rechnungen/invoices?party_id=…`). Die Akte zeigt Modulkarten im Tab „Belege“
(seit 0.25; der Tab fehlt, wenn keine Karte sichtbar ist), nur für im Mandanten aktive Module;
ein Fehler in der Karte erscheint nur dort. Karten zeigen die Belegliste, keine Kennzahlen.

Knöpfe in der Kopfzeile der Akte (seit Kern 0.46), z. B. „Neue Mail“ neben „E-Mail
schreiben“, meldet ein Modul als `partyActions` an (gleiche Felder wie `PartyCard`). Die
Komponente bekommt `{ partyId }`, stellt nur den Knopf dar und lädt beim Anzeigen nichts;
sichtbar nur mit aktivem Modul und Recht.

Kennzahlen (seit Kern 0.26) stehen in der Karte „Kennzahlen“ oben in der Übersicht der Akte.
Ein Modul meldet dafür `partyStats` an (gleiche Felder wie `PartyCard`); die Komponente gibt
nur Kacheln zurück, keine eigene Karte:

```tsx
import { formatMoney, StatTile, YearBars, type PartyStats } from "@auvo/core";

export const partyStats: PartyStats[] = [
  { key: "rechnungen", permission: "rechnungen.read", order: 10, load: () => import("./Stats").then((m) => m.Stats) },
];

export function Stats({ partyId }: { partyId: string }) {
  const s = usePartySummary(partyId).data;          // eigene Route des Moduls
  if (!s) return <StatTile label="Rechnungen" value="" hint="Lädt …" />;
  return (
    <>
      <StatTile label="Überfällig" value={formatMoney(s.overdue_total)} hint="2 Rechnungen"
        tone="warn" to={`/rechnungen?kunde=${partyId}&status=overdue`} />
      <StatTile label="Umsatz je Jahr" value="" wide>
        <YearBars label="Umsatz netto je Jahr" format={(v) => formatMoney(String(v))}
          data={[{ label: "2025", value: 800 }, { label: "2026", value: 1200, note: "bis heute" }]} />
      </StatTile>
    </>
  );
}
```

`tone="warn"` nur zusammen mit Text, der den Grund nennt (nie Farbe allein); `to` verlinkt
auf eine gefilterte Liste. `YearBars` ist ein einreihiges Balkendiagramm mit Anzeige beim
Zeigen und einer Tabelle für Screenreader; negative Werte (z. B. Verlust eines Monats) stehen
seit Kern 0.33 als Balken nach unten in der Warnfarbe unter einer Nulllinie. Ein Fehler betrifft nur die Kacheln des Moduls.

### Karten auf den Seiten anderer Module (seit Kern 0.34)

Ein Modul kann auf seinen Seiten Plätze anbieten, an denen andere Module Karten zeigen, z. B.
das Lager eine Karte „Lager“ auf der Artikelseite. Der Platz heißt `<eigentümer>.<name>` und
gehört dem Modul vor dem Punkt; es zeigt ihn mit

```tsx
import { ModuleSlot } from "@auvo/core";

<ModuleSlot slot="artikel.item" id={item.id} />
```

und beschreibt in seiner Doku, wofür `id` steht. Andere Module liefern Karten in ihrer
`index.tsx`:

```tsx
import type { SlotCard } from "@auvo/core";

export const slotCards: Record<string, SlotCard[]> = {
  "artikel.item": [
    { key: "bestand", permission: "lager.read", order: 10, load: () => import("./ItemStock").then((m) => m.ItemStock) },
  ],
};
```

Die Komponente bekommt `{ id }` und zeigt eine ganze `<Card>`. Sichtbar ist sie nur, wenn das
Modul aktiv ist und der Benutzer das Recht hat; ein Fehler zeigt nur in dieser Karte eine
Meldung. Ohne Karten zeigt `ModuleSlot` nichts. Karten auf eigene Plätze werden ignoriert.

Der Kern hat den Platz `core.header` in der Kopfzeile jeder Seite (seit 0.74, `id` ist leer), z. B.
für die laufende Stoppuhr. Dort nur schmale Inhalte ohne `<Card>` zeigen, sonst `null`.

### Tabs auf den Seiten anderer Module (seit Kern 0.35)

Wie Karten, aber als eigener Tab einer Detailseite (z. B. „Lager“ auf der Artikelseite). Das
anbietende Modul hängt die Tabs an seine eigenen an:

```tsx
const extra = useSlotTabs("artikel.item", item.id);
<DetailTabs label="Bereiche des Artikels" tabs={[...eigeneTabs, ...extra]} />
```

Andere Module liefern sie in der `index.tsx` (`SlotTab` = `SlotCard` mit `label`):

```tsx
export const slotTabs: Record<string, SlotTab[]> = {
  "artikel.item": [{ key: "lager", label: "Lager", permission: "lager.read", load: () => import("./ItemTab").then((m) => m.ItemTab) }],
};
```

Die Komponente bekommt `{ id }` und zeigt den Inhalt des Tabs (eine oder mehrere Karten). Der
Schlüssel des Tabs in der Adresse ist `<modul>.<key>` (`?tab=lager.lager`).

Kennzahlen anderer Module im Kopf (seit 0.35.1): Das anbietende Modul gibt einen Kartenplatz in
`extraFigures` aus, `<DetailHeader … extraFigures={<ModuleSlot slot="artikel.figures" id={id}
fallback={null} />} />`; die Karten der anderen Module liefern statt einer `<Card>` nur
`<FigureItem label="Bestand" value="12 Stück" tone="warn" />` (oder nichts).

### Spalten in den Listen anderer Module (seit Kern 0.51)

Ein Modul kann Spalten zur Liste eines anderen Moduls beitragen, z. B. Bestand und Verfügbar
aus dem Lager in der Artikelliste. Die Liste bindet den Platz ein:

```tsx
const extra = useListColumns("artikel.items", rows.map((r) => r.id));
// je Spalte eine Überschrift (c.label, c.align), je Zeile:
<td><ListCellView cell={extra.cell(c.key, row.id)} /></td>
```

Andere Module liefern die Spalten in der `index.tsx`. `fetch` holt die Werte für alle Zeilen
der Seite in einem Aufruf und gibt je ID eine Zelle zurück (`text`, optional `title` und
`tone: "warn" | "muted"`); fehlende IDs bleiben leer:

```tsx
export const listColumns: Record<string, ListColumn[]> = {
  "artikel.items": [
    { key: "bestand", label: "BESTAND", permission: "lager.read", align: "right",
      fetch: async (ids) => ({ [ids[0]]: { text: "12" } }) },
  ],
};
```

Sichtbar nur mit aktivem Modul und Recht; scheitert die Abfrage, bleibt die Spalte leer.
Sortieren nach diesen Spalten geht nicht (die Liste kennt die Werte nicht). Plätze: Artikel
`artikel.items` (Produkte; ID = Artikel bzw. Grundartikel).

### Seitenaufbau und Bausteine (seit Kern 0.35)

Module bauen ihre Seiten aus denselben Bausteinen, damit alles gleich aussieht und bedienbar ist:

- **Detailseiten** (Belege, Stammdaten): `DetailHeader` (bleibt beim Scrollen stehen: zurück,
  Nummer, Titel, Badges, Kennzahlen `figures`, Aktionen, „Ungespeichert“ und Speichern-Knopf
  über `dirty`/`onSave`) und `DetailTabs` (Tabs mit `?tab=` in der Adresse, Pfeiltasten,
  `count`, `hidden`, optionale Seitenspalte `aside`). Gerendert wird nur der offene Tab
  (`render`); Formularzustand gehört deshalb in die Seite. `useUnsavedChanges(dirty)` warnt vor
  dem Verlassen (nicht beim Tabwechsel); vor einer eigenen Weiterleitung nach dem Speichern
  `allowNext()` aufrufen.
- **Listen:** `SearchBar` (meldet nach kurzer Pause), `FilterChips` (eine Auswahl, `undefined`
  = alle) und `FilterChip` (an/aus), `Pagination`, `useListParams()` (Zustand in der Adresse,
  Filter springen auf Seite 1).
- **Status:** `<Badge tone="good">Bezahlt</Badge>` mit `neutral | info | good | warn | accent |
  cancelled`; das Modul ordnet seinen Status Ton und Text zu.
- **Hinweise anderer Module** (z. B. vom Lager nach dem Speichern): `setNotices("<bereich>",
  liste)` in der Mutation, `<Notices scope="<bereich>" />` auf der Seite; `NoticeBar` für eigene.
- **Rückfragen:** `const dialog = useDialog()`, dann `await dialog.confirm({ title, message,
  confirmLabel, danger })`, `dialog.prompt({ title, label, minLength })` (Text oder `null`),
  `dialog.alert({ title, message })`. Nie `window.confirm`/`alert`.
- **Partner wählen:** `<PartyPicker label="Lieferant" only="supplier" value={…} onChange={…} />`.
- **Verlauf:** `<HistoryCard entityType="<modul>.<objekt>" entityId={id} />` (nur mit
  `audit.view`), z. B. als Tab „Verlauf“.

### Widgets für das Dashboard (seit Kern 0.32)

Es gibt ein Haupt-Dashboard (`/`) und seit Kern 0.40 je Bereich der Navigation eins
(`/dashboard/<bereich>`, oben im Untermenü). Jedes stellt der Benutzer selbst zusammen (Start
mit der Vorlage seiner Rolle für dieses Dashboard). Ein Modul liefert Widgets in der `index.tsx`:

```tsx
import type { DashboardWidget, WidgetProps } from "@auvo/core";

export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "offen",                                  // gespeichert als "rechnungen.offen"
    title: "Offene Rechnungen",
    description: "Offene und überfällige Rechnungen mit Summe.",
    permission: "rechnungen.read",
    size: { w: 6, h: 4, minW: 3, minH: 3 },        // 12 Spalten, eine Zeile etwa 80 px
    settings: [
      { key: "limit", label: "Anzahl", type: "number", min: 1, max: 20, default: 5 },
      { key: "nur_ueberfaellig", label: "Nur überfällige", type: "boolean", default: false },
    ],
    // areas: ["verkauf"],                         // optional, seit 0.40 (siehe unten)
    load: () => import("./OffenWidget").then((m) => m.OffenWidget),
  },
];

export function OffenWidget({ config, w, h }: WidgetProps) { … }  // nur der Inhalt
```

Überschrift, Rahmen, Bearbeiten und das Formular für `settings` (Typen `select`, `number`,
`text`, `boolean`, je mit `default`) kommen vom Kern; `config` enthält immer alle Einstellungen
mit Standardwerten. `w`/`h` ist die Größe in Rasterzellen, z. B. um bei kleinen Widgets weniger
zu zeigen. Die Daten holt das Widget über eigene Routen des Moduls (Summen im Backend
berechnen, nicht im Browser). Keine erfundenen Zahlen: ohne Daten einen Hinweis zeigen. Widgets
abgeschalteter Module oder ohne Recht fehlen im Katalog und auf dem Dashboard, bleiben aber im
gespeicherten Layout. Ein Fehler betrifft nur das Widget. Beispiel: `examples/auvo-erp-hallo`.

Standardauswahl der Bereichs-Dashboards (seit 0.40): Ohne eigenes Dashboard und ohne Vorlage
zeigt ein Bereich die Widgets der Module, die dort Menüeinträge haben (`group` von
`ctx.add_menu_item`). Mit `areas` legt ein Widget die Bereiche selbst fest, z. B. `["finanzen",
"verkauf"]`, oder mit `[]` gar keinen. Im Katalog steht jedes Widget auf jedem Dashboard zur
Wahl, die des Bereichs zuerst.

## Tests

`pip install -e "<pfad-zum-kern>/backend[test]" -e .`, dann `pytest`. Das Plugin
`auvo_erp.testing` liefert `db_url` (Testdatenbank, migriert Kern und installierte Module),
`tenant_id`, `admin_id`, `api` (angemeldeter Administrator mit Zwei-Faktor), `anon` und Hilfen
wie `add_user`, `assign_role`, `login`. Testdatenbank wie im Kern über `~/.auvo-test-db.env`
oder `AUVO_TEST_DATABASE_URL`.
