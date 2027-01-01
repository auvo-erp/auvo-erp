"""Tests mit dem Plugin des Kerns; PayPal POS ist nachgebildet, nichts geht ins Netz."""

import json
import urllib.parse

import pytest
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_auftraege import AuftraegeModul
from auvo_erp_buchhaltung import BuchhaltungModul
from auvo_erp_lager import LagerModul
from auvo_erp_rechnungen import RechnungenModul

from auvo_erp_maerkte import MaerkteModul, pos

pytest_plugins = ["auvo_erp.testing"]


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("lager", lambda: LagerModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("rechnungen", lambda: RechnungenModul),
        ("buchhaltung", lambda: BuchhaltungModul),
        ("maerkte", lambda: MaerkteModul),
    ]


class FakePos:
    """Nachgebildetes PayPal POS: Verkäufe in `purchases`, Fehler über `status`."""

    def __init__(self):
        self.purchases: list[dict] = []
        self.key = "geheimer-schluessel"
        self.denied: set[str] = set()  # Hosts ohne Recht
        self.status = 200
        self.calls: list[str] = []
        self.products: dict[str, dict] = {}
        self.fees: list[dict] = []
        self.refuse: str | None = None  # dieses Produkt lehnt die App ab

    def request(self, method, url, headers, body=None):
        self.calls.append(f"{method} {url}")
        parts = urllib.parse.urlsplit(url)
        params = dict(urllib.parse.parse_qsl(parts.query))
        if parts.path == "/token":
            form = dict(urllib.parse.parse_qsl(body.decode()))
            if form["assertion"] != self.key:
                return 400, {"error": "invalid_grant"}
            return 200, {"access_token": "zugang", "expires_in": 7200}
        assert headers["Authorization"] == "Bearer zugang"
        if parts.hostname in self.denied:
            return 403, {}
        if self.status != 200:
            return self.status, {}
        if "/organizations/self/products" in parts.path and method != "GET":
            return self.save_product(method, parts.path, json.loads(body))
        if parts.path == "/v2/accounts/liquid/transactions":
            begin = int(params["offset"])
            return 200, {"data": self.fees[begin : begin + int(params["limit"])]}
        if parts.path != "/purchases/v2":
            return 200, {}
        rows = sorted(self.purchases, key=lambda p: p["timestamp"])
        rows = [
            p
            for p in rows
            if params.get("startDate", "") <= p["timestamp"][:19] < params.get("endDate", "9")
        ]
        begin = int(params.get("lastPurchaseHash", 0))
        page = rows[begin : begin + int(params["limit"])]
        # wie über das Netz: nur JSON-Werte
        return 200, json.loads(
            json.dumps({"purchases": page, "lastPurchaseHash": str(begin + len(page))})
        )

    def save_product(self, method, path, body):
        if body["name"] == self.refuse:
            return 422, {}
        known = body["uuid"] in self.products
        if method == "POST":
            if known:
                return 409, {}
        elif not known or not path.endswith(body["uuid"]):
            return 404, {}
        self.products[body["uuid"]] = body
        return (201 if method == "POST" else 204), {}


@pytest.fixture
def fake(monkeypatch):
    f = FakePos()
    monkeypatch.setattr(pos, "_request", f.request)
    return f
