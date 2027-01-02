"""Die Geschichte der Beispielfirma, abgespielt über die API wie in der Oberfläche.

Jeder Schritt hat einen Tag („vor n Tagen“). Gespielt wird streng nach Datum, weil Rechnungen
aufsteigende Daten brauchen und Belegnummern das Jahr tragen. Namen, Adressen und Konten sind
erfunden, Mailadressen liegen auf example.com, Telefonnummern im Bereich für erfundene Nummern.
"""

import json
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import httpx2

from .papers import Booking, iban, pdf, statement

MODULES = {
    "artikel",
    "angebote",
    "auftraege",
    "rechnungen",
    "eingangsrechnungen",
    "bank",
    "buchhaltung",
    "lager",
}
OWN_IBAN = iban(1000001)
DATED_RANGES = {  # Nummernkreise mit Jahr
    "angebote.angebot": "A{jahr}{nr:05}",
    "auftraege.auftrag": "AT{jahr}{nr:05}",
    "rechnungen.rechnung": "R{jahr}{nr:05}",
    "eingangsrechnungen.beleg": "ER{jahr}-{nr:05}",
    "lager.wareneingang": "WE{jahr}{nr:05}",
}
COMPANY = {
    "company_name": "Tischlerei Erlenbach (Beispielfirma)",
    "street": "Werkhof 7",
    "postal_code": "10115",
    "city": "Berlin",
    "phone": "030 23125 100",
    "email": "werkstatt@example.com",
    "website": "https://example.com",
    "managers": "Jona Erlenbach",
    "tax_number": "21/815/08150",
    "vat_id": "DE123456788",
    "bank_holder": "Tischlerei Erlenbach",
    "bank_name": "Beispielbank",
    "iban": OWN_IBAN,
}

# Schlüssel: Firma oder (Vorname, Nachname), Straße, PLZ, Ort, Ansprechpartner, Besonderheiten
CUSTOMERS: dict[str, tuple] = {
    "cafe": ("Café Morgenrot", "Lindenallee 12", "10115", "Berlin", ("Mira", "Sander"), {}),
    "praxis": ("Praxis Dr. Seidel", "Marktplatz 3", "14467", "Potsdam", ("Kim", "Seidel"), {}),
    "verwaltung": (
        "Hausverwaltung Brandt GmbH",
        "Ringstraße 48",
        "12043",
        "Berlin",
        ("Alex", "Brandt"),
        {"tags": ["Stammkunde"]},
    ),
    "laden": (
        "Fundstück Wohnladen",
        "Kastanienweg 21",
        "10435",
        "Berlin",
        ("Noa", "Winter"),
        {"skonto_percent": "2", "skonto_days": 8, "tags": ["Händler", "Stammkunde"]},
    ),
    "bibliothek": (
        "Stadtbibliothek Lindental",
        "Schulplatz 1",
        "15711",
        "Königs Wusterhausen",
        ("Robin", "Kaya"),
        {
            "invoice_format": "xrechnung",
            "leitweg_id": "04011000-1234512345-06",
            "payment_terms_days": 30,
        },
    ),
    "buero": ("Architekturbüro Nordlicht", "Kanalufer 9", "10999", "Berlin", ("Ela", "Roth"), {}),
    "kita": ("Kita Pusteblume e. V.", "Gartenstraße 5", "13187", "Berlin", ("Toni", "Lang"), {}),
    "albers": (("Renate", "Albers"), "Birkenweg 14", "14482", "Potsdam", None, {}),
    "okafor": (("Tim", "Okafor"), "Seestraße 77", "13353", "Berlin", None, {}),
    "vogt": (("Lena", "Vogt"), "Mühlenstraße 30", "13187", "Berlin", None, {}),
}
SUPPLIERS = {
    "holz": ("Holzhandel Weser GmbH", "Sägewerkstraße 2", "27568", "Bremerhaven"),
    "beschlag": ("Beschläge Krüger KG", "Industrieweg 16", "33602", "Bielefeld"),
    "oel": ("Naturöl Hansen", "Hafenstraße 8", "24937", "Flensburg"),
    "maschine": ("Maschinen Peters GmbH", "Gewerbepark 11", "39104", "Magdeburg"),
}

# Art, Name, Einheit, Verkauf brutto, Einkauf netto, Gruppe, Beschreibung
ITEMS = {
    "stunde": ("service", "Tischlerarbeit", "HUR", "73.78", None, "Arbeitszeit", None),
    "montage": ("service", "Montage vor Ort", "HUR", "78.54", None, "Arbeitszeit", None),
    "anfahrt": ("service", "Anfahrt bis 30 km", "LS", "41.65", None, "Arbeitszeit", None),
    "brett": (
        "product",
        "Schneidebrett Eiche, 40 × 25 cm",
        "C62",
        "49.00",
        "14.50",
        "Aus der Werkstatt",
        "Massive Eiche, geölt, mit Saftrille.",
    ),
    "hocker": (
        "product",
        "Hocker Buche, 45 cm",
        "C62",
        "129.00",
        "38.00",
        "Aus der Werkstatt",
        "Buche massiv, gezapft und verleimt.",
    ),
    "pflegeoel": ("product", "Holzöl, 500 ml", "C62", "18.90", "8.20", "Aus der Werkstatt", None),
    "platte": (
        "product",
        "Leimholzplatte Eiche, 200 × 80 cm, 27 mm",
        "C62",
        "189.00",
        "96.00",
        "Material",
        None,
    ),
    "multiplex": (
        "product",
        "Multiplexplatte Birke, 250 × 125 cm, 18 mm",
        "C62",
        "139.00",
        "71.00",
        "Material",
        None,
    ),
    "scharnier": ("product", "Topfscharnier, 110°", "C62", "4.90", "1.85", "Material", None),
}
STORAGE = {  # Lagerplatz, Mindestbestand
    "brett": ("Regal A1", 15),
    "hocker": ("Regal A2", 4),
    "pflegeoel": ("Regal A3", 12),
    "platte": ("Plattenlager", 20),
    "multiplex": ("Plattenlager", 4),
    "scharnier": ("Schrank C", 50),
}


PRIVATE = "Privatentnahme"
DASHBOARD = [  # Startseite der Beispielfirma, zwei Spalten
    {"id": f"demo{n}", "widget": widget, "x": n % 2 * 6, "y": n // 2 * 4, "w": 6, "h": 4}
    for n, widget in enumerate(
        (
            "rechnungen.offen",
            "angebote.offen",
            "auftraege.uebersicht",
            "eingangsrechnungen.faellig",
            "bank.buchungen",
            "lager.lager",
        )
    )
]


class StoryError(RuntimeError):
    """Ein Schritt wurde von der API abgelehnt."""


def euro(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


class Story:
    def __init__(self, client: httpx2.AsyncClient, today: date) -> None:
        self.client = client
        self.today = today
        self.ids: dict[str, str] = {}  # Schlüssel → ID
        self.docs: dict[str, dict] = {}  # Schlüssel → letzte Antwort der API
        self.bookings: list[Booking] = []
        self.settle: list[tuple[str, str]] = []  # (Art, Schlüssel): beim Kontoauszug zuordnen
        self.steps: list[tuple[int, int, Callable[[], Awaitable[None]]]] = []
        self.year: int | None = None

    # ---------- Werkzeug ----------

    def day(self, ago: int) -> date:
        """Tag vor `ago` Tagen; am Wochenende der Freitag davor."""
        d = self.today - timedelta(days=ago)
        return d - timedelta(days=max(0, d.weekday() - 4))

    async def call(self, method: str, path: str, **kwargs) -> Any:
        r = await self.client.request(method, "/api" + path, **kwargs)
        if r.status_code >= 400:
            raise StoryError(f"{method} {path}: {r.status_code} {r.text[:600]}")
        return r.json() if r.content else None

    async def post(self, path: str, data: Any = None) -> Any:
        return await self.call("POST", path, json=data)

    def at(self, ago: int, step: Callable[[], Awaitable[None]]) -> None:
        self.steps.append((-ago, len(self.steps), step))

    async def play(self) -> None:
        for minus_ago, _, step in sorted(self.steps, key=lambda s: s[:2]):
            await self._numbers_for(self.day(-minus_ago).year)
            await step()
        await self._numbers_for(self.today.year)

    async def _numbers_for(self, year: int) -> None:
        """Nummern tragen das Jahr der Vergabe, also heute: für frühere Jahre fest eintragen."""
        if year == self.year:
            return
        self.year = year
        for key, fmt in DATED_RANGES.items():
            value = fmt if year == self.today.year else fmt.replace("{jahr}", str(year))
            await self.call("PATCH", f"/number-ranges/{key}", json={"format": value})

    def line(self, key: str, quantity: Any = 1, text: str | None = None) -> dict:
        line = {"kind": "item", "item_id": self.ids[key], "quantity": str(quantity)}
        return line | ({"description": text} if text else {})

    @staticmethod
    def free(name: str, gross: str, quantity: Any = 1, unit: str = "C62", text: str = "") -> dict:
        return {
            "kind": "free",
            "name": name,
            "description": text or None,
            "quantity": str(quantity),
            "unit": unit,
            "unit_price_gross": gross,
            "tax_rate": 19,
        }

    # ---------- Stammdaten ----------

    async def basics(self) -> None:
        await self.call("PUT", "/company", json=COMPANY)
        einvoice = await self.call("GET", "/rechnungen/einvoice/status")
        values = {"einvoice_contact_name": "Jona Erlenbach"}
        if einvoice["validator"] is None:  # ohne Prüfdienst nur mit Hinweis festschreiben
            values["einvoice_strict"] = False
        await self.call("PUT", "/modules/rechnungen/settings", json={"values": values})

        for n, (key, row) in enumerate(CUSTOMERS.items(), 1):
            name, street, postal_code, city, contact, extra = row
            person = isinstance(name, tuple)
            who = name if person else contact
            data = {
                "kind": "person" if person else "company",
                "email": f"{key}@example.com",
                "phone": f"030 23125 {200 + n}",
                "addresses": [{"street": street, "postal_code": postal_code, "city": city}],
                "bank_accounts": [{"iban": iban(2000000 + n)}],
                **extra,
            }
            if person:
                data |= {"first_name": name[0], "last_name": name[1]}
            else:
                data["company_name"] = name
                data["contacts"] = [{"first_name": who[0], "last_name": who[1], "is_primary": True}]
            self.ids[key] = (await self.post("/parties", data))["id"]
        for n, (key, (name, street, postal_code, city)) in enumerate(SUPPLIERS.items(), 1):
            data = {
                "kind": "company",
                "company_name": name,
                "is_customer": False,
                "is_supplier": True,
                "email": f"{key}@example.com",
                "phone": f"030 23125 {300 + n}",
                "addresses": [{"street": street, "postal_code": postal_code, "city": city}],
                "bank_accounts": [{"iban": iban(3000000 + n)}],
            }
            self.ids[key] = (await self.post("/parties", data))["id"]

        groups: dict[str, str] = {}
        for key, (kind, name, unit, gross, cost, group, text) in ITEMS.items():
            if group not in groups:
                category = await self.post("/artikel/categories", {"name": group, "kind": kind})
                groups[group] = category["id"]
            data = {
                "kind": kind,
                "name": name,
                "unit": unit,
                "price_gross": gross,
                "purchase_price_net": cost,
                "category_id": groups[group],
                "description": text,
            }
            self.ids[key] = (await self.post("/artikel/items", data))["id"]
        for key, (place, minimum) in STORAGE.items():
            data = {"bin": place, "min_stock": minimum}
            await self.call("PUT", f"/lager/items/{self.ids[key]}", json=data)

    # ---------- Verkauf ----------

    def quote(self, ago: int, key: str, party: str, subject: str, lines: list, status="open"):
        """status: draft | open | declined | accepted (der Auftrag nimmt es an)"""

        async def step() -> None:
            data = {
                "party_id": self.ids[party],
                "quote_date": str(self.day(ago)),
                "subject": subject,
                "lines": [fn() for fn in lines],
            }
            doc = await self.post("/angebote/quotes", data)
            if status != "draft":
                doc = await self.post(f"/angebote/quotes/{doc['id']}/finalize")
            if status == "declined":
                await self.post(f"/angebote/quotes/{doc['id']}/status", {"status": "declined"})
            self.docs[key] = doc

        self.at(ago, step)

    def order(
        self,
        ago: int,
        key: str,
        party: str,
        subject: str = "",
        lines: list | None = None,
        *,
        quote: str | None = None,
        due: int,
        confirm: bool = True,
        working: bool = False,
    ):
        """Auftrag aus einem Angebot oder frei; due: Liefertermin vor n Tagen (negativ: künftig)"""

        async def step() -> None:
            dates = {"order_date": str(self.day(ago)), "delivery_date": str(self.day(due))}
            if quote:
                doc = await self.post(f"/auftraege/orders/from-quote/{self.docs[quote]['id']}")
                await self.call("PATCH", f"/auftraege/orders/{doc['id']}", json=dates)
            else:
                data = {"party_id": self.ids[party], "subject": subject, **dates}
                data["lines"] = [fn() for fn in lines or []]
                doc = await self.post("/auftraege/orders", data)
            if confirm:
                doc = await self.post(f"/auftraege/orders/{doc['id']}/confirm")
            if working:
                path = f"/auftraege/orders/{doc['id']}/status"
                doc = await self.post(path, {"status": "in_progress"})
            self.docs[key] = doc

        self.at(ago, step)

    def deliver(self, ago: int, order: str, quantities: list[int] | None = None, done=True):
        async def step() -> None:
            doc = self.docs[order]
            data: dict[str, Any] = {"kind": "delivery_note", "delivery_date": str(self.day(ago))}
            if quantities:
                data["lines"] = [
                    {"line_id": line["id"], "quantity": n}
                    for line, n in zip(doc["lines"], quantities, strict=True)
                    if n
                ]
            path = f"/auftraege/orders/{doc['id']}"
            doc = await self.post(path + "/documents", data)
            for status in ("in_progress", "done"):
                if done and doc["status"] not in (status, "done"):
                    doc = await self.post(path + "/status", {"status": status})
            self.docs[order] = doc

        self.at(ago, step)

    def invoice(
        self,
        ago: int,
        key: str,
        *,
        order: str | None = None,
        kind: str = "invoice",
        percent: int | None = None,
        party: str = "",
        subject: str = "",
        lines: list | None = None,
        paid: int | None = None,
        skonto: bool = False,
        assign: bool = True,
        draft: bool = False,
    ):
        """paid: Zahlungseingang vor n Tagen; assign=False lässt ihn in der Bank offen"""

        async def step() -> None:
            day = str(self.day(ago))
            if order:
                data: dict[str, Any] = {"kind": kind}
                if percent:
                    data["advance_percent"] = percent
                path = f"/rechnungen/invoices/from-order/{self.docs[order]['id']}"
                doc = await self.post(path, data)
                changes = {"invoice_date": day, "service_date": day}
                doc = await self.call("PATCH", f"/rechnungen/invoices/{doc['id']}", json=changes)
            else:
                data = {"party_id": self.ids[party], "subject": subject, "invoice_date": day}
                data["lines"] = [fn() for fn in lines or []]
                doc = await self.post("/rechnungen/invoices", data)
            if not draft:
                doc = await self.post(f"/rechnungen/invoices/{doc['id']}/finalize")
            self.docs[key] = doc
            if paid is not None:
                amount = euro(doc["amount_due"])
                text = f"Rechnung {doc['number']}"
                if skonto:
                    amount = euro(amount * Decimal("0.98"))
                    text += " abzgl. 2 % Skonto"
                who = party or self._party_of(order)
                self.bookings.append(
                    Booking(self.day(paid), amount, *self._account(who), text=text)
                )
                if assign:
                    self.settle.append(("invoices", key))

        self.at(ago, step)

    def _party_of(self, order: str | None) -> str:
        party_id = self.docs[order or ""]["party_id"]
        return next(k for k, v in self.ids.items() if v == party_id)

    def _account(self, party: str) -> tuple[str, str]:
        if party in SUPPLIERS:
            number = 3000001 + list(SUPPLIERS).index(party)
            return SUPPLIERS[party][0], iban(number)
        name = CUSTOMERS[party][0]
        label = " ".join(name) if isinstance(name, tuple) else name
        return label, iban(2000001 + list(CUSTOMERS).index(party))

    # ---------- Einkauf und Lager ----------

    def purchase(
        self,
        ago: int,
        key: str,
        supplier: str,
        number: str,
        lines: list[tuple],
        *,
        paid: int | None = None,
        terms: int = 14,
        draft: bool = False,
    ):
        """lines: (Artikel oder Text, Menge, Einzelpreis netto[, Konto]); Artikel ins Lager"""

        async def step() -> None:
            day = self.day(ago)
            rows, goods, listing = [], [], []
            total = Decimal(0)
            for what, quantity, price, *account in lines:
                row = {"name": what, "quantity": quantity, "unit_price": price, "tax_rate": 19}
                if what in ITEMS:
                    row |= {"name": ITEMS[what][1], "item_id": self.ids[what]}
                    goods.append({"item_id": self.ids[what], "quantity": quantity})
                else:
                    row["no_item"] = True
                if account:
                    row["account"] = account[0]
                rows.append(row)
                total += quantity * Decimal(price)
                listing.append(f"{quantity} x {row['name']}: je {price} EUR netto")
            name, street, postal_code, city = SUPPLIERS[supplier]
            vat = euro(total * Decimal("0.19"))
            paper = [
                f"Rechnung {number}",
                f"{name}, {street}, {postal_code} {city}",
                f"Rechnungsdatum {day:%d.%m.%Y}",
                "An: Tischlerei Erlenbach, Werkhof 7, 10115 Berlin",
                "",
                *listing,
                "",
                f"Netto {euro(total)} EUR, Umsatzsteuer 19 % {vat} EUR",
                f"Gesamt {euro(total) + vat} EUR",
                "",
                "Erfundener Beleg aus den Beispieldaten von AuVo ERP",
            ]
            data = {
                "party_id": self.ids[supplier],
                "supplier_number": number,
                "invoice_date": str(day),
                "due_date": str(day + timedelta(days=terms)),
                "iban": self._account(supplier)[1],
                "lines": rows,
            }
            doc = await self.post("/eingangsrechnungen/invoices", data)
            path = f"/eingangsrechnungen/invoices/{doc['id']}"
            files = {"file": (f"{number}.pdf", pdf(paper), "application/pdf")}
            await self.call("POST", path + "/files", files=files)
            if draft:
                return
            doc = await self.post(path + "/book")
            self.docs[key] = doc
            if goods:
                receipt = await self.post(
                    "/lager/receipts",
                    {
                        "party_id": self.ids[supplier],
                        "receipt_date": str(day),
                        "delivery_note": f"LS-{number}",
                        "invoice_id": doc["id"],
                        "lines": goods,
                    },
                )
                await self.post(f"/lager/receipts/{receipt['id']}/book")
            if paid is not None:
                amount = -euro(doc["total_gross"])
                name, account_iban = self._account(supplier)
                self.bookings.append(
                    Booking(self.day(paid), amount, name, account_iban, f"Rechnung {number}")
                )
                self.settle.append(("purchases", key))

        self.at(ago, step)

    def stock(self, ago: int, item: str, quantity: int, reason: str, kind: str = "correction"):
        async def step() -> None:
            data = {
                "item_id": self.ids[item],
                "quantity": quantity,
                "reason_kind": kind,
                "reason": reason,
                "movement_date": str(self.day(ago)),
            }
            await self.post("/lager/corrections", data)

        self.at(ago, step)

    def small_receipt(self, ago: int, supplier: str, category: str, gross: str, rate: int = 19):
        """Kleinbeleg, bar bezahlt"""

        async def step() -> None:
            day = self.day(ago)
            data = {
                "supplier": supplier,
                "day": str(day),
                "category": category,
                "paid_with": "cash",
                "amounts": [{"tax_rate": rate, "gross": gross}],
            }
            paper = pdf([supplier, f"{day:%d.%m.%Y}", f"{gross} EUR inkl. {rate} % USt", "Bar"])
            doc = await self.call(
                "POST",
                "/eingangsrechnungen/receipts",
                data={"data": json.dumps(data)},
                files={"file": ("beleg.pdf", paper, "application/pdf")},
            )
            await self.post(f"/eingangsrechnungen/invoices/{doc['id']}/book")

        self.at(ago, step)

    # ---------- Bank ----------

    def regular(self) -> dict[str, tuple[str, int]]:
        """Regelmäßige Ausgänge ohne Beleg; liefert Text → (Konto, Steuersatz)."""
        costs = [  # alle n Tage, zuerst vor, Betrag, Empfänger, Text, Konto, Steuersatz
            (30, 340, "850.00", "Werkhof Vermietung", "Miete Werkstatt", "4210", 0),
            (30, 335, "47.60", "Beispiel Telekom", "Telefon und Internet", "4920", 19),
            (30, 332, "164.22", "Stadtwerke Beispielstadt", "Abschlag Strom", "4240", 19),
            (30, 328, "96.50", "Tankstelle am Ring", "Diesel Transporter", "4530", 19),
            (90, 325, "186.40", "Beispiel Versicherung", "Betriebshaftpflicht", "4360", 0),
            (90, 320, "9.90", "Beispielbank", "Kontoführung", "4970", 0),
        ]
        accounts = {}
        for n, (every, first, amount, name, text, account, rate) in enumerate(costs, 1):
            accounts[text] = (account, rate)
            for ago in range(first, 0, -every):
                self.bookings.append(
                    Booking(self.day(ago), -Decimal(amount), name, iban(4000000 + n), text)
                )
        return accounts

    async def bank(self, accounts: dict[str, tuple[str, int]], open_days: int) -> None:
        """Kontoauszug einlesen und zuordnen; Ausgaben der letzten Tage bleiben zum Üben offen."""
        account = await self.post(
            "/bank/accounts", {"name": "Geschäftskonto", "iban": OWN_IBAN, "business_only": True}
        )
        bookings = sorted(self.bookings, key=lambda b: b.day)
        balance = Decimal("6500.00") + sum(b.amount for b in bookings)
        data = statement(bookings, account=OWN_IBAN, balance=balance, on=self.day(0))
        files = {"file": ("kontoauszug.xml", data, "application/xml")}
        await self.call("POST", "/bank/imports", files=files)
        lines: dict[str, dict] = {}
        others = []
        offset = 0
        while True:
            query = f"?account_id={account['id']}&limit=200&offset={offset}"
            page = await self.call("GET", "/bank/lines" + query)
            for line in page["items"]:
                if line["remittance"] in accounts:
                    others.append(line)
                else:
                    lines[line["remittance"]] = line
            offset += 200
            if offset >= page["total"]:
                break
        for kind, key in self.settle:
            doc = self.docs[key]
            number = doc["number"] if kind == "invoices" else doc["supplier_number"]
            text = next(t for t in lines if t.split(" abzgl.")[0] == f"Rechnung {number}")
            allocation = {
                "invoice_id": doc["id"],
                "amount": str(abs(Decimal(lines[text]["amount"]))),
            }
            if "Skonto" in text:
                allocation["write_off_rest"] = "skonto"
            await self.post(
                f"/bank/lines/{lines[text]['id']}/{kind}", {"allocations": [allocation]}
            )
        recent = str(self.today - timedelta(days=open_days))
        for line in others:
            if line["booking_date"] >= recent:
                continue
            number, rate = accounts[line["remittance"]]
            data = {"account": number, "tax_rate": rate, "note": line["remittance"]}
            await self.post(f"/bank/lines/{line['id']}/other", data)


async def tell(client: httpx2.AsyncClient, today: date, say: Callable[[str], None]) -> None:
    """Alles anlegen. `client` ist als Administrator angemeldet."""
    s = Story(client, today)
    say("Firma, Kunden, Lieferanten und Artikel")
    await s.basics()

    # Positionen entstehen erst beim Abspielen, dann stehen die IDs fest
    def item(key: str, quantity: Any = 1, text: str | None = None) -> Callable[[], dict]:
        return lambda: s.line(key, quantity, text)

    def free(*args, **kwargs) -> Callable[[], dict]:
        return lambda: s.free(*args, **kwargs)

    # Anfangsbestand und Einkauf
    s.stock(345, "brett", 30, "Anfangsbestand")
    s.stock(345, "hocker", 6, "Anfangsbestand")
    s.stock(345, "pflegeoel", 10, "Anfangsbestand")
    s.purchase(
        338, "e1", "holz", "HW-4711", [("platte", 14, "96.00"), ("multiplex", 8, "71.00")], paid=325
    )
    s.purchase(312, "e2", "beschlag", "K-20815", [("scharnier", 120, "1.85")], paid=300)
    s.purchase(
        290,
        "e3",
        "maschine",
        "MP-3307",
        [("Wartung Formatkreissäge", 1, "340.00", "4806")],
        paid=276,
    )
    s.purchase(246, "e4", "holz", "HW-5102", [("platte", 10, "96.00")], paid=232)
    s.purchase(210, "e5", "oel", "H-0934", [("pflegeoel", 36, "8.20")], paid=196)
    s.purchase(152, "e6", "holz", "HW-5688", [("multiplex", 10, "73.50")], paid=139)
    s.purchase(94, "e7", "beschlag", "K-23190", [("scharnier", 80, "1.92")], paid=81)
    s.purchase(64, "e8", "holz", "HW-6240", [("platte", 8, "98.50")], paid=50)
    s.purchase(18, "e9", "holz", "HW-6513", [("platte", 6, "98.50")], terms=30)
    s.purchase(9, "e10", "beschlag", "K-24077", [("Auszüge, 50 cm, Paar", 12, "16.40", "3400")])
    s.purchase(2, "e11", "oel", "H-1288", [("pflegeoel", 24, "8.60")], draft=True)
    s.small_receipt(83, "Parkhaus Mitte", "reise", "6.00")
    s.small_receipt(41, "Baumarkt am Ring", "werkzeug", "34.95")
    s.small_receipt(13, "Schreibwaren Blatt", "buero", "18.40")
    for ago, item_key, quantity in ((250, "brett", 40), (130, "brett", 30), (75, "hocker", 10)):
        s.stock(ago, item_key, quantity, "Aus eigener Fertigung")
    for ago, item_key, quantity, reason in (
        (270, "platte", -9, "Café-Tresen"),
        (165, "multiplex", -9, "Regale Bibliothek"),
        (150, "scharnier", -48, "Regale Bibliothek"),
        (143, "platte", -6, "Esstisch und Bänke"),
        (74, "multiplex", -5, "Garderoben Kita"),
        (26, "platte", -7, "Bett, in Arbeit"),
    ):
        s.stock(ago, item_key, quantity, f"Verbraucht: {reason}", "other")

    # Verkauf: vom Angebot bis zur Zahlung
    s.quote(
        334,
        "a1",
        "cafe",
        "Tresen und Rückwand",
        [
            free("Tresen Eiche, 3,20 m", "4165.00", text="Mit Kühlfach-Ausschnitt, geölt."),
            free("Rückwand mit Regalböden", "1547.00"),
            item("montage", 10),
        ],
        "accepted",
    )
    s.order(326, "o1", "cafe", quote="a1", due=280)
    s.invoice(324, "r1", order="o1", kind="advance", percent=40, paid=314)
    s.deliver(280, "o1")
    s.invoice(278, "r2", order="o1", kind="final", paid=266)

    s.invoice(
        300,
        "r3",
        party="verwaltung",
        subject="Türen richten, Treppenhaus Ringstraße",
        lines=[item("stunde", 6), item("anfahrt"), free("Türbänder, Satz", "27.90", 4, "SET")],
        paid=288,
    )
    s.quote(
        270,
        "a2",
        "praxis",
        "Empfang und Wartebereich",
        [
            free("Empfangstheke Multiplex, weiß", "3213.00"),
            item("hocker", 4),
            item("montage", 8),
        ],
        "accepted",
    )
    s.order(260, "o2", "praxis", quote="a2", due=227)
    s.deliver(227, "o2")
    s.invoice(225, "r4", order="o2", paid=214)
    s.order(240, "o3", "laden", "Schneidebretter zum Verkauf", [item("brett", 25)], due=236)
    s.deliver(236, "o3")
    s.invoice(235, "r5", order="o3", paid=228, skonto=True)

    s.quote(
        206,
        "a3",
        "bibliothek",
        "Regale Kinderbereich",
        [
            free("Regal Birke, 180 × 90 cm", "649.00", 8, text="Kanten gerundet, kippsicher."),
            free("Sitzstufen mit Stauraum", "1190.00", 2),
            item("montage", 12),
        ],
        "accepted",
    )
    s.order(196, "o4", "bibliothek", quote="a3", due=160)
    s.deliver(160, "o4")
    s.invoice(158, "r6", order="o4", paid=131)

    s.quote(
        186,
        "a4",
        "albers",
        "Esstisch Eiche mit zwei Bänken",
        [
            free("Esstisch Eiche, 220 × 95 cm", "2380.00"),
            free("Sitzbank Eiche, 180 cm", "595.00", 2),
        ],
        "accepted",
    )
    s.order(177, "o5", "albers", quote="a4", due=140)
    s.invoice(175, "r7", order="o5", kind="advance", percent=30, paid=170)
    s.deliver(140, "o5")
    s.invoice(139, "r8", order="o5", kind="final", paid=128)
    s.invoice(
        149,
        "r9",
        party="verwaltung",
        subject="Kellertüren erneuern",
        lines=[free("Kellertür Fichte", "238.00", 5), item("montage", 9), item("anfahrt", 2)],
        paid=137,
    )
    s.quote(
        127,
        "a5",
        "buero",
        "Besprechungstisch",
        [free("Besprechungstisch, 300 × 110 cm", "2975.00"), item("pflegeoel", 2)],
        "accepted",
    )
    s.order(118, "o6", "buero", quote="a5", due=90)
    s.deliver(90, "o6")
    s.invoice(88, "r10", order="o6", paid=76)
    s.quote(
        112,
        "a6",
        "kita",
        "Garderoben für zwei Gruppen",
        [free("Garderobe mit 12 Fächern", "1071.00", 2), item("montage", 6)],
        "accepted",
    )
    s.quote(
        108,
        "a7",
        "okafor",
        "Treppe überarbeiten",
        [item("stunde", 24), free("Stufen Eiche, aufgesattelt", "166.60", 14)],
        "declined",
    )
    s.order(101, "o7", "kita", quote="a6", due=70)
    s.deliver(70, "o7")
    s.invoice(69, "r11", order="o7", paid=58)
    s.order(61, "o8", "laden", "Nachbestellung", [item("brett", 40), item("hocker", 6)], due=30)
    s.deliver(52, "o8", [25, 0], done=False)
    s.deliver(30, "o8")
    s.invoice(29, "r12", order="o8", paid=22, skonto=True)
    # überfällig, für das Mahnwesen
    s.invoice(
        47,
        "r13",
        party="verwaltung",
        subject="Fensterläden reparieren",
        lines=[item("stunde", 7), item("anfahrt"), free("Beschläge und Kleinteile", "64.26")],
    )
    s.quote(
        50,
        "a8",
        "okafor",
        "Gartenbank",
        [free("Gartenbank Robinie, 160 cm", "714.00")],
    )
    s.quote(
        45,
        "a9",
        "vogt",
        "Bett mit Schubladen",
        [free("Bett Eiche, 180 × 200 cm", "2856.00", text="Vier Schubladen, Kopfteil geneigt.")],
        "accepted",
    )
    s.order(38, "o9", "vogt", quote="a9", due=-12, working=True)
    s.invoice(37, "r14", order="o9", kind="advance", percent=50, paid=31)
    s.quote(
        25,
        "a10",
        "praxis",
        "Schrankwand Behandlungszimmer",
        [free("Schrankwand, 4,10 m", "4403.00"), item("montage", 8), item("scharnier", 24)],
        "accepted",
    )
    s.order(15, "o10", "praxis", quote="a10", due=-25)
    s.invoice(
        12,
        "r15",
        party="cafe",
        subject="Zwei Sitzbänke und Pflege des Tresens",
        lines=[free("Sitzbank Eiche, 140 cm", "486.00", 2), item("pflegeoel", 3), item("anfahrt")],
        paid=1,
        assign=False,
    )
    s.quote(
        8,
        "a11",
        "buero",
        "Regalwand Archiv",
        [free("Regalwand Birke, 5,40 m", "3689.00"), item("montage", 10)],
    )
    s.invoice(
        6,
        "r16",
        party="buero",
        subject="Tischplatte nachschleifen",
        lines=[item("stunde", 3), item("anfahrt")],
    )
    s.quote(5, "a12", "kita", "Spielpodest", [free("Spielpodest mit Rampe", "1844.50")])
    s.quote(
        3,
        "a13",
        "albers",
        "Anrichte passend zum Esstisch",
        [free("Anrichte Eiche", "1785.00")],
        "draft",
    )
    s.order(
        2,
        "o11",
        "laden",
        "Bretter für den Frühjahrsmarkt",
        [item("brett", 20)],
        due=-14,
        confirm=False,
    )
    s.invoice(
        1,
        "r17",
        party="verwaltung",
        subject="Briefkastenanlage befestigen",
        lines=[item("stunde", 2), item("anfahrt")],
        draft=True,
    )

    accounts = s.regular()
    for ago in range(338, 0, -30):  # Privatentnahmen sind keine Betriebsausgabe
        amount = Decimal("-1400.00")
        s.bookings.append(Booking(s.day(ago), amount, "Jona Erlenbach", iban(5000001), PRIVATE))
    accounts[PRIVATE] = ("1800", 0)
    say("Angebote, Aufträge, Rechnungen, Einkauf und Lager (dauert etwa eine Minute)")
    await s.play()
    say("Kontoauszug und Buchhaltung")
    await s.bank(accounts, open_days=12)
    asset = {
        "name": "Formatkreissäge",
        "group": "andere",
        "acquired_on": str(s.day(700)),
        "cost": "8900.00",
        "life_years": 8,
        "supplier": SUPPLIERS["maschine"][0],
    }
    await s.post(f"/buchhaltung/anlagen?year={today.year}", asset)
    for year in sorted({s.day(338).year, today.year}):
        vat = {"method": "ist", "interval": "quarter"}
        await s.call("PUT", f"/buchhaltung/ustva/years/{year}", json=vat)
    await s.call("PUT", "/dashboard", json={"items": DASHBOARD})
    favorites = {"value": ["/angebote", "/rechnungen", "/eingangsrechnungen", "/bank"]}
    await s.call("PUT", "/me/preferences/nav.favorites", json=favorites)
