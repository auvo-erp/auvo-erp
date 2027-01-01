"""Kern 0.17: Kunden, eigene Felder und Nummernkreise für Importe aus Altsystemen."""

import asyncio

import pytest

from auvo_erp import core_api

FIRMA = {
    "kind": "company",
    "number": "000001",
    "company_name": "Muster GmbH",
    "email": "info@example.com",
    "payment_terms_days": 30,
    "addresses": [
        {"kind": "billing", "street": "Hauptstr. 1", "postal_code": "12345", "city": "Ort"}
    ],
}
KONTAKT = {"dolibarr_id": 7, "first_name": "Erika", "last_name": "Muster", "email": "e@example.com"}


def run(db_url, tenant_id, fn, *, commit=True):
    """fn(session) in einer Sitzung des Mandanten ausführen."""
    from auvo_erp.db import make_engine, make_sessionmaker
    from auvo_erp.tenants import set_tenant_now

    async def go():
        engine = make_engine(db_url)
        try:
            async with make_sessionmaker(engine)() as session:
                await set_tenant_now(session, tenant_id)
                result = await fn(session)
                if commit:
                    await session.commit()
                else:
                    await session.rollback()
                return result
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_kunde_anlegen_und_wiederholt_aktualisieren(api, db_url, tenant_id):
    r = api.post(
        "/api/fields",
        json={"entity": "party", "key": "branche", "label": "Branche", "field_type": "text"},
    )
    assert r.status_code == 201

    async def first(session):
        return await core_api.import_party(
            session,
            dolibarr_id=11,
            data={**FIRMA, "custom": {"branche": "Druck"}},
            contacts=[KONTAKT],
        )

    res = run(db_url, tenant_id, first)
    assert res.created and res.changed == []
    party = api.get(f"/api/parties/{res.party_id}").json()
    assert party["number"] == "000001" and party["custom"] == {"branche": "Druck"}
    assert party["contacts"][0]["is_primary"] and party["addresses"][0]["is_default"]

    # In AuVo ergänzter Ansprechpartner bleibt beim nächsten Lauf erhalten
    api.post(f"/api/parties/{res.party_id}/contacts", json={"last_name": "Neu"})

    # Zweiter Lauf ohne Änderung: nichts geändert, nichts doppelt
    again = run(db_url, tenant_id, first)
    assert again.party_id == res.party_id and not again.created and again.changed == []

    async def changed(session):
        return await core_api.import_party(
            session,
            dolibarr_id=11,
            data={
                **FIRMA,
                "company_name": "Muster AG",
                "addresses": [{**FIRMA["addresses"][0], "city": "Neustadt"}],
            },
            contacts=[{**KONTAKT, "phone": "0123"}, {"dolibarr_id": 8, "last_name": "Zwei"}],
            archived=True,
        )

    res2 = run(db_url, tenant_id, changed)
    assert set(res2.changed) == {"Firma", "Archiviert", "Ansprechpartner", "Adresse"}
    party = api.get(f"/api/parties/{res.party_id}").json()
    assert party["display_name"] == "Muster AG" and party["archived_at"]
    assert len(party["addresses"]) == 1 and party["addresses"][0]["city"] == "Neustadt"
    assert sorted(c["last_name"] for c in party["contacts"]) == ["Muster", "Neu", "Zwei"]
    assert party["custom"] == {"branche": "Druck"}  # nicht mitgeschickt: bleibt

    # Audit-Log wie bei Änderungen in der Oberfläche
    log = api.get("/api/audit", params={"entity_type": "party", "entity_id": res.party_id}).json()
    assert any("Muster AG" in str(e) for e in log["items"])


def test_ohne_nummer_aus_dem_kreis_und_probelauf(api, db_url, tenant_id):
    async def go(session):
        await core_api.reserve_numbers(session, "party", 75, number_format="{nr:06}")
        return await core_api.import_party(
            session, dolibarr_id=3, data={"kind": "person", "last_name": "Ohne Nummer"}
        )

    # Probelauf: alles zurückgerollt
    res = run(db_url, tenant_id, go, commit=False)
    assert res.created
    assert api.get("/api/parties", params={"q": "Ohne Nummer"}).json()["total"] == 0

    res = run(db_url, tenant_id, go)
    assert api.get(f"/api/parties/{res.party_id}").json()["number"] == "000076"
    # Zähler nie rückwärts, Format nach der ersten Vergabe fest
    run(db_url, tenant_id, lambda s: core_api.reserve_numbers(s, "party", 10))
    with pytest.raises(core_api.ImportRejected, match="Format"):
        run(
            db_url,
            tenant_id,
            lambda s: core_api.reserve_numbers(s, "party", 80, number_format="K{nr}"),
        )
    with pytest.raises(core_api.ImportRejected, match="doppelte"):
        run(db_url, tenant_id, lambda s: core_api.reserve_numbers(s, "party", 90))


def test_abgelehnte_datensaetze(api, db_url, tenant_id):
    api.post("/api/parties", json={"kind": "person", "last_name": "Da", "number": "000001"})

    def reject(data, contacts=()):
        async def go(session):
            return await core_api.import_party(session, dolibarr_id=5, data=data, contacts=contacts)

        with pytest.raises(core_api.ImportRejected) as exc:
            run(db_url, tenant_id, go)
        return exc.value.messages

    assert reject(FIRMA) == ["Kundennummer 000001 ist schon vergeben (Da)"]
    assert reject({"kind": "company"}) == [
        "Firmenname ist Pflicht für Firmen und Einzelunternehmer"
    ]
    msgs = reject(
        {"kind": "person", "last_name": "X", "email": "kaputt", "custom": {"gibtsnicht": 1}}
    )
    assert msgs == ["E-Mail: keine gültige E-Mail-Adresse"]
    assert reject({"kind": "person", "last_name": "X", "custom": {"gibtsnicht": 1}}) == [
        "Eigenes Feld, gibtsnicht: Unbekanntes Feld"
    ]
    assert reject(
        {"kind": "person", "last_name": "X"}, [{"dolibarr_id": 1, "last_name": "Y", "email": "z"}]
    ) == ["Ansprechpartner 1, E-Mail: keine gültige E-Mail-Adresse"]
    addr = {"kind": "billing", "street": "S", "postal_code": "1", "city": "O"}
    assert reject({"kind": "person", "last_name": "X", "addresses": [addr]}) == [
        "Adresse 1: Deutsche Postleitzahl muss fünfstellig sein"
    ]


def test_eigene_felder_anlegen(api, db_url, tenant_id):
    async def go(session):
        created = await core_api.ensure_field_definition(
            session,
            entity="party",
            key="lieferantennummer",
            label="Lieferantennummer",
            field_type="text",
        )
        select = await core_api.ensure_field_definition(
            session,
            entity="party",
            key="quelle",
            label="Quelle",
            field_type="select",
            options=[("messe", "Messe")],
        )
        again = await core_api.ensure_field_definition(
            session,
            entity="party",
            key="quelle",
            label="Anders",
            field_type="select",
            options=[("messe", "Messe"), ("web", "Website")],
        )
        return created, select, again

    assert run(db_url, tenant_id, go) == (True, True, False)
    fields = {f["key"]: f for f in api.get("/api/fields", params={"entity": "party"}).json()}
    assert fields["quelle"]["label"] == "Quelle"
    assert [o["key"] for o in fields["quelle"]["config"]["options"]] == ["messe", "web"]

    async def bad(session):
        await core_api.ensure_field_definition(
            session, entity="party", key="Groß", label="X", field_type="text"
        )

    with pytest.raises(core_api.ImportRejected, match="Schlüssel|ungültiges Format"):
        run(db_url, tenant_id, bad)


def test_zuordnung_dolibarr_ids(api, db_url, tenant_id):
    async def go(session):
        a = await core_api.import_party(session, dolibarr_id=1, data={**FIRMA, "number": None})
        b = await core_api.import_party(
            session, dolibarr_id=2, data={"kind": "person", "last_name": "B"}
        )
        return a.party_id, b.party_id

    a, b = run(db_url, tenant_id, go)
    assert run(db_url, tenant_id, core_api.dolibarr_party_ids) == {1: a, 2: b}
