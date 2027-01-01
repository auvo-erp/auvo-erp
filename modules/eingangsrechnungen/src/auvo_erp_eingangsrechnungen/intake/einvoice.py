"""E-Rechnungen lesen (EN 16931): XRechnung, ZUGFeRD/Factur-X und Peppol BIS in beiden Syntaxen,
UN/CEFACT CII und OASIS UBL 2.1 (Rechnung und Gutschrift).

Portiert aus dem Dolibarr-Modul AuVo Rechnungsimport (`auvorechnungsimport_einvoice.php`):
`parse_einvoice()` liefert ein von der Syntax unabhängiges Modell nach den Begriffen der
EN 16931. Beträge als `Decimal` (None, wenn nicht angegeben), Datumsangaben als `date`.

Sicherheit: Dokumente mit DTD oder Entity-Deklaration werden abgelehnt, bevor lxml sie liest;
der Parser löst keine Entities auf und lädt nichts aus dem Netz (Schutz vor XXE).
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from lxml import etree

CII = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
NS_CII = {
    "rsm": CII,
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100",
}
UBL = "urn:oasis:names:specification:ubl:schema:xsd:{}-2"
NS_UBL = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
_UNSAFE = re.compile(rb"<!DOCTYPE\b|<!ENTITY\b", re.IGNORECASE)


@dataclass
class Address:
    line1: str = ""
    line2: str = ""
    line3: str = ""
    postcode: str = ""
    city: str = ""
    country: str = ""


@dataclass
class Party:
    name: str = ""
    trading_name: str = ""
    vat_id: str = ""
    tax_id: str = ""  # Steuernummer (BT-32)
    legal_id: str = ""
    address: Address | None = None
    contact_name: str = ""
    phone: str = ""
    email: str = ""
    ids: list[tuple[str, str]] = field(default_factory=list)  # (Kennung, Schema)


@dataclass
class Line:
    name: str = ""
    description: str = ""
    seller_item_id: str = ""  # BT-155, Artikelnummer des Lieferanten
    buyer_item_id: str = ""  # BT-156, unsere Artikelnummer
    gtin: str = ""  # BT-157 mit Schema 0160
    quantity: Decimal | None = None
    unit_code: str = ""  # UN/ECE Rec. 20, z. B. C62, HUR
    net_price: Decimal | None = None  # BT-146 je Basismenge
    base_quantity: Decimal | None = None  # BT-149
    net_amount: Decimal | None = None  # BT-131
    vat_category: str = ""
    vat_rate: Decimal | None = None


@dataclass
class AllowanceCharge:
    is_charge: bool
    amount: Decimal | None
    reason: str = ""
    vat_category: str = ""
    vat_rate: Decimal | None = None


@dataclass
class VatRow:
    category: str
    rate: Decimal | None
    basis: Decimal | None
    tax: Decimal | None
    exemption_reason: str = ""


@dataclass
class PaymentMeans:
    code: str = ""
    iban: str = ""
    bic: str = ""
    account_name: str = ""


@dataclass
class Totals:
    line_total: Decimal | None = None
    allowance_total: Decimal | None = None
    charge_total: Decimal | None = None
    tax_basis: Decimal | None = None  # BT-109 netto
    tax_total: Decimal | None = None  # BT-110
    grand_total: Decimal | None = None  # BT-112 brutto
    prepaid: Decimal | None = None
    rounding: Decimal | None = None
    due_payable: Decimal | None = None  # BT-115


@dataclass
class EInvoice:
    syntax: str  # cii | ubl
    number: str = ""
    type_code: str = ""
    is_credit_note: bool = False
    issue_date: date | None = None
    due_date: date | None = None
    currency: str = ""
    buyer_reference: str = ""
    order_reference: str = ""
    period_start: date | None = None
    period_end: date | None = None
    payment_terms: str = ""
    notes: list[str] = field(default_factory=list)
    preceding_invoices: list[str] = field(default_factory=list)
    seller: Party | None = None
    buyer: Party | None = None
    delivery_date: date | None = None
    remittance: str = ""  # BT-83 Verwendungszweck
    payment_means: list[PaymentMeans] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    allowances: list[AllowanceCharge] = field(default_factory=list)
    vat_breakdown: list[VatRow] = field(default_factory=list)
    totals: Totals = field(default_factory=Totals)
    attachments: int = 0  # eingebettete Anlagen (BG-24)

    @property
    def iban_means(self) -> PaymentMeans | None:
        """Erste Zahlungsart mit Konto des Lieferanten, sonst die erste."""
        for pm in self.payment_means:
            if pm.iban:
                return pm
        return self.payment_means[0] if self.payment_means else None


def _parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
        remove_comments=True,
    )


def looks_like_xml(data: bytes) -> bool:
    head = data[:512].lstrip(b"\xef\xbb\xbf \t\r\n")
    return head.startswith(b"<")


def parse_einvoice(data: bytes) -> EInvoice | None:
    """E-Rechnung aus XML lesen; None, wenn es keine EN-16931-Rechnung ist oder das XML
    unsicher bzw. kaputt ist."""
    if not data.strip() or b"\0" in data or _UNSAFE.search(data):
        return None
    try:
        root = etree.fromstring(data, _parser())
    except etree.XMLSyntaxError:
        return None
    qname = etree.QName(root)
    if qname.localname == "CrossIndustryInvoice" and qname.namespace == CII:
        return _parse_cii(root)
    if qname.localname in ("Invoice", "CreditNote") and qname.namespace == UBL.format(
        qname.localname
    ):
        return _parse_ubl(root, qname.localname == "CreditNote")
    return None


# ---------- Hilfen ----------


class _X:
    """XPath relativ zu einem Knoten, mit festen Namensräumen."""

    def __init__(self, ns: dict[str, str]) -> None:
        self.ns = ns

    def nodes(self, q: str, ctx) -> list:
        return ctx.xpath(q, namespaces=self.ns)

    def first(self, q: str, ctx):
        found = self.nodes(q, ctx)
        return found[0] if found else None

    def str(self, q: str, ctx) -> str:
        n = self.first(q, ctx)
        if n is None:
            return ""
        return (n if isinstance(n, str) else "".join(n.itertext())).strip()

    def num(self, q: str, ctx) -> Decimal | None:
        return to_decimal(self.str(q, ctx))

    def attr(self, q: str, name: str, ctx) -> str:
        n = self.first(q, ctx)
        return (n.get(name) or "").strip() if n is not None else ""


def to_decimal(value: str) -> Decimal | None:
    value = value.strip()
    if not value:
        return None
    try:
        d = Decimal(value)
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def parse_date(raw: str) -> date | None:
    """CII-Format 102 (JJJJMMTT) oder ISO (JJJJ-MM-TT)."""
    raw = raw.strip()
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", raw) or re.match(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


# ---------- CII ----------


def _parse_cii(root) -> EInvoice:
    x = _X(NS_CII)
    inv = EInvoice(syntax="cii")
    doc = x.first("rsm:ExchangedDocument", root)
    tx = x.first("rsm:SupplyChainTradeTransaction", root)
    if doc is not None:
        inv.number = x.str("ram:ID", doc)
        inv.type_code = x.str("ram:TypeCode", doc)
        inv.issue_date = parse_date(x.str("ram:IssueDateTime/udt:DateTimeString", doc))
        inv.notes = [x.str("ram:Content", n) for n in x.nodes("ram:IncludedNote", doc)]
    inv.is_credit_note = inv.type_code == "381"
    if tx is None:
        return inv
    ag = x.first("ram:ApplicableHeaderTradeAgreement", tx)
    dl = x.first("ram:ApplicableHeaderTradeDelivery", tx)
    st = x.first("ram:ApplicableHeaderTradeSettlement", tx)

    if ag is not None:
        inv.buyer_reference = x.str("ram:BuyerReference", ag)
        inv.order_reference = x.str("ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID", ag)
        inv.seller = _cii_party(x, x.first("ram:SellerTradeParty", ag))
        inv.buyer = _cii_party(x, x.first("ram:BuyerTradeParty", ag))
        inv.attachments = len(x.nodes('ram:AdditionalReferencedDocument[ram:TypeCode = "916"]', ag))
    if dl is not None:
        inv.delivery_date = parse_date(
            x.str(
                "ram:ActualDeliverySupplyChainEvent/ram:OccurrenceDateTime/udt:DateTimeString", dl
            )
        )
    if st is not None:
        inv.currency = x.str("ram:InvoiceCurrencyCode", st)
        inv.period_start = parse_date(
            x.str("ram:BillingSpecifiedPeriod/ram:StartDateTime/udt:DateTimeString", st)
        )
        inv.period_end = parse_date(
            x.str("ram:BillingSpecifiedPeriod/ram:EndDateTime/udt:DateTimeString", st)
        )
        inv.due_date = parse_date(
            x.str("ram:SpecifiedTradePaymentTerms/ram:DueDateDateTime/udt:DateTimeString", st)
        )
        terms = [
            "".join(n.itertext()).strip()
            for n in x.nodes("ram:SpecifiedTradePaymentTerms/ram:Description", st)
        ]
        inv.payment_terms = "\n".join(t for t in terms if t)
        inv.preceding_invoices = [
            x.str("ram:IssuerAssignedID", n) for n in x.nodes("ram:InvoiceReferencedDocument", st)
        ]
        inv.remittance = x.str("ram:PaymentReference", st)
        for pm in x.nodes("ram:SpecifiedTradeSettlementPaymentMeans", st):
            account = "ram:PayeePartyCreditorFinancialAccount"
            inv.payment_means.append(
                PaymentMeans(
                    code=x.str("ram:TypeCode", pm),
                    iban=x.str(f"{account}/ram:IBANID", pm)
                    or x.str(f"{account}/ram:ProprietaryID", pm),
                    account_name=x.str(f"{account}/ram:AccountName", pm),
                    bic=x.str("ram:PayeeSpecifiedCreditorFinancialInstitution/ram:BICID", pm),
                )
            )
        for t in x.nodes("ram:ApplicableTradeTax", st):
            inv.vat_breakdown.append(
                VatRow(
                    category=x.str("ram:CategoryCode", t),
                    rate=x.num("ram:RateApplicablePercent", t),
                    basis=x.num("ram:BasisAmount", t),
                    tax=x.num("ram:CalculatedAmount", t),
                    exemption_reason=x.str("ram:ExemptionReason", t),
                )
            )
        for c in x.nodes("ram:SpecifiedTradeAllowanceCharge", st):
            inv.allowances.append(
                AllowanceCharge(
                    is_charge=x.str("ram:ChargeIndicator/udt:Indicator", c).lower() == "true",
                    amount=x.num("ram:ActualAmount", c),
                    reason=x.str("ram:Reason", c),
                    vat_category=x.str("ram:CategoryTradeTax/ram:CategoryCode", c),
                    vat_rate=x.num("ram:CategoryTradeTax/ram:RateApplicablePercent", c),
                )
            )
        s = x.first("ram:SpecifiedTradeSettlementHeaderMonetarySummation", st)
        if s is not None:
            tax_total = None
            for n in x.nodes("ram:TaxTotalAmount", s):
                # BT-110 in Rechnungswährung (ein zweites Element kann BT-111 tragen)
                if tax_total is None or n.get("currencyID") == inv.currency:
                    tax_total = to_decimal("".join(n.itertext()))
            inv.totals = Totals(
                line_total=x.num("ram:LineTotalAmount", s),
                allowance_total=x.num("ram:AllowanceTotalAmount", s),
                charge_total=x.num("ram:ChargeTotalAmount", s),
                tax_basis=x.num("ram:TaxBasisTotalAmount", s),
                tax_total=tax_total,
                grand_total=x.num("ram:GrandTotalAmount", s),
                prepaid=x.num("ram:TotalPrepaidAmount", s),
                rounding=x.num("ram:RoundingAmount", s),
                due_payable=x.num("ram:DuePayableAmount", s),
            )

    for li in x.nodes("ram:IncludedSupplyChainTradeLineItem", tx):
        gtin = ""
        for g in x.nodes("ram:SpecifiedTradeProduct/ram:GlobalID", li):
            if g.get("schemeID") == "0160":
                gtin = "".join(g.itertext()).strip()
        agreement = "ram:SpecifiedLineTradeAgreement/ram:NetPriceProductTradePrice"
        settle = "ram:SpecifiedLineTradeSettlement"
        inv.lines.append(
            Line(
                name=x.str("ram:SpecifiedTradeProduct/ram:Name", li),
                description=x.str("ram:SpecifiedTradeProduct/ram:Description", li),
                seller_item_id=x.str("ram:SpecifiedTradeProduct/ram:SellerAssignedID", li),
                buyer_item_id=x.str("ram:SpecifiedTradeProduct/ram:BuyerAssignedID", li),
                gtin=gtin,
                quantity=x.num("ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", li),
                unit_code=x.attr(
                    "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", "unitCode", li
                ),
                net_price=x.num(f"{agreement}/ram:ChargeAmount", li),
                base_quantity=x.num(f"{agreement}/ram:BasisQuantity", li),
                net_amount=x.num(
                    f"{settle}/ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount",
                    li,
                ),
                vat_category=x.str(f"{settle}/ram:ApplicableTradeTax/ram:CategoryCode", li),
                vat_rate=x.num(f"{settle}/ram:ApplicableTradeTax/ram:RateApplicablePercent", li),
            )
        )
    return inv


def _cii_party(x: _X, node) -> Party | None:
    if node is None:
        return None
    p = Party(name=x.str("ram:Name", node))
    p.ids = [("".join(n.itertext()).strip(), "") for n in x.nodes("ram:ID", node)]
    p.ids += [
        ("".join(n.itertext()).strip(), n.get("schemeID") or "")
        for n in x.nodes("ram:GlobalID", node)
    ]
    p.legal_id = x.str("ram:SpecifiedLegalOrganization/ram:ID", node)
    p.trading_name = x.str("ram:SpecifiedLegalOrganization/ram:TradingBusinessName", node)
    for n in x.nodes("ram:SpecifiedTaxRegistration/ram:ID", node):
        value = "".join(n.itertext()).strip()
        if n.get("schemeID") == "VA":
            p.vat_id = value
        else:
            p.tax_id = value
    a = x.first("ram:PostalTradeAddress", node)
    if a is not None:
        p.address = Address(
            line1=x.str("ram:LineOne", a),
            line2=x.str("ram:LineTwo", a),
            line3=x.str("ram:LineThree", a),
            postcode=x.str("ram:PostcodeCode", a),
            city=x.str("ram:CityName", a),
            country=x.str("ram:CountryID", a),
        )
    c = x.first("ram:DefinedTradeContact", node)
    if c is not None:
        p.contact_name = x.str("ram:PersonName", c) or x.str("ram:DepartmentName", c)
        p.phone = x.str("ram:TelephoneUniversalCommunication/ram:CompleteNumber", c)
        p.email = x.str("ram:EmailURIUniversalCommunication/ram:URIID", c)
    if not p.email:
        uri = x.first("ram:URIUniversalCommunication/ram:URIID", node)
        if uri is not None and uri.get("schemeID") == "EM":
            p.email = "".join(uri.itertext()).strip()
    return p


# ---------- UBL ----------


def _parse_ubl(root, is_credit_note: bool) -> EInvoice:
    tag = "CreditNote" if is_credit_note else "Invoice"
    x = _X(NS_UBL)
    inv = EInvoice(syntax="ubl")
    inv.number = x.str("cbc:ID", root)
    inv.type_code = x.str(f"cbc:{tag}TypeCode", root)
    inv.is_credit_note = is_credit_note or inv.type_code == "381"
    inv.issue_date = parse_date(x.str("cbc:IssueDate", root))
    inv.due_date = parse_date(
        x.str("cbc:DueDate", root) or x.str("cac:PaymentMeans/cbc:PaymentDueDate", root)
    )
    for n in x.nodes("cbc:Note", root):
        text = "".join(n.itertext()).strip()
        # BT-21 hat in UBL kein Element: Konvention „#Betreffcode#Text“
        m = re.match(r"^#([A-Z]{3})#(.*)$", text, re.S)
        inv.notes.append(m[2] if m else text)
    inv.currency = x.str("cbc:DocumentCurrencyCode", root)
    inv.buyer_reference = x.str("cbc:BuyerReference", root)
    order = x.str("cac:OrderReference/cbc:ID", root)
    inv.order_reference = "" if order.upper() == "NA" else order
    inv.period_start = parse_date(x.str("cac:InvoicePeriod/cbc:StartDate", root))
    inv.period_end = parse_date(x.str("cac:InvoicePeriod/cbc:EndDate", root))
    terms = ["".join(n.itertext()).strip() for n in x.nodes("cac:PaymentTerms/cbc:Note", root)]
    inv.payment_terms = "\n".join(t for t in terms if t)
    inv.preceding_invoices = [
        x.str("cbc:ID", n)
        for n in x.nodes("cac:BillingReference/cac:InvoiceDocumentReference", root)
    ]
    inv.seller = _ubl_party(x, x.first("cac:AccountingSupplierParty/cac:Party", root))
    inv.buyer = _ubl_party(x, x.first("cac:AccountingCustomerParty/cac:Party", root))
    inv.delivery_date = parse_date(x.str("cac:Delivery/cbc:ActualDeliveryDate", root))

    for pm in x.nodes("cac:PaymentMeans", root):
        if not inv.remittance:
            inv.remittance = x.str("cbc:PaymentID", pm)
        inv.payment_means.append(
            PaymentMeans(
                code=x.str("cbc:PaymentMeansCode", pm),
                iban=x.str("cac:PayeeFinancialAccount/cbc:ID", pm),
                account_name=x.str("cac:PayeeFinancialAccount/cbc:Name", pm),
                bic=x.str("cac:PayeeFinancialAccount/cac:FinancialInstitutionBranch/cbc:ID", pm),
            )
        )
    tax_total = None
    for tt in x.nodes("cac:TaxTotal", root):
        subs = x.nodes("cac:TaxSubtotal", tt)
        if not subs and tax_total is not None:
            continue  # zweites TaxTotal mit BT-111
        tax_total = x.num("cbc:TaxAmount", tt)
        for sub in subs:
            inv.vat_breakdown.append(
                VatRow(
                    category=x.str("cac:TaxCategory/cbc:ID", sub),
                    rate=x.num("cac:TaxCategory/cbc:Percent", sub),
                    basis=x.num("cbc:TaxableAmount", sub),
                    tax=x.num("cbc:TaxAmount", sub),
                    exemption_reason=x.str("cac:TaxCategory/cbc:TaxExemptionReason", sub),
                )
            )
    for c in x.nodes("cac:AllowanceCharge", root):
        inv.allowances.append(
            AllowanceCharge(
                is_charge=x.str("cbc:ChargeIndicator", c).lower() == "true",
                amount=x.num("cbc:Amount", c),
                reason=x.str("cbc:AllowanceChargeReason", c),
                vat_category=x.str("cac:TaxCategory/cbc:ID", c),
                vat_rate=x.num("cac:TaxCategory/cbc:Percent", c),
            )
        )
    lm = x.first("cac:LegalMonetaryTotal", root)
    if lm is not None:
        inv.totals = Totals(
            line_total=x.num("cbc:LineExtensionAmount", lm),
            allowance_total=x.num("cbc:AllowanceTotalAmount", lm),
            charge_total=x.num("cbc:ChargeTotalAmount", lm),
            tax_basis=x.num("cbc:TaxExclusiveAmount", lm),
            tax_total=tax_total,
            grand_total=x.num("cbc:TaxInclusiveAmount", lm),
            prepaid=x.num("cbc:PrepaidAmount", lm),
            rounding=x.num("cbc:PayableRoundingAmount", lm),
            due_payable=x.num("cbc:PayableAmount", lm),
        )
    line_tag = "CreditNoteLine" if is_credit_note else "InvoiceLine"
    qty_tag = "CreditedQuantity" if is_credit_note else "InvoicedQuantity"
    for li in x.nodes(f"cac:{line_tag}", root):
        gtin = ""
        for g in x.nodes("cac:Item/cac:StandardItemIdentification/cbc:ID", li):
            if g.get("schemeID") == "0160":
                gtin = "".join(g.itertext()).strip()
        inv.lines.append(
            Line(
                name=x.str("cac:Item/cbc:Name", li),
                description=x.str("cac:Item/cbc:Description", li),
                seller_item_id=x.str("cac:Item/cac:SellersItemIdentification/cbc:ID", li),
                buyer_item_id=x.str("cac:Item/cac:BuyersItemIdentification/cbc:ID", li),
                gtin=gtin,
                quantity=x.num(f"cbc:{qty_tag}", li),
                unit_code=x.attr(f"cbc:{qty_tag}", "unitCode", li),
                net_price=x.num("cac:Price/cbc:PriceAmount", li),
                base_quantity=x.num("cac:Price/cbc:BaseQuantity", li),
                net_amount=x.num("cbc:LineExtensionAmount", li),
                vat_category=x.str("cac:Item/cac:ClassifiedTaxCategory/cbc:ID", li),
                vat_rate=x.num("cac:Item/cac:ClassifiedTaxCategory/cbc:Percent", li),
            )
        )
    inv.attachments = len(
        x.nodes('cac:AdditionalDocumentReference[not(cbc:DocumentTypeCode = "130")]', root)
    )
    return inv


def _ubl_party(x: _X, node) -> Party | None:
    if node is None:
        return None
    p = Party(
        name=x.str("cac:PartyLegalEntity/cbc:RegistrationName", node),
        trading_name=x.str("cac:PartyName/cbc:Name", node),
        legal_id=x.str("cac:PartyLegalEntity/cbc:CompanyID", node),
    )
    p.name = p.name or p.trading_name
    for n in x.nodes("cac:PartyIdentification/cbc:ID", node):
        if n.get("schemeID") != "SEPA":  # BT-90 Gläubiger-ID
            p.ids.append(("".join(n.itertext()).strip(), n.get("schemeID") or ""))
    for ts in x.nodes("cac:PartyTaxScheme", node):
        if x.str("cac:TaxScheme/cbc:ID", ts).upper() == "VAT":
            p.vat_id = x.str("cbc:CompanyID", ts)
        else:
            p.tax_id = x.str("cbc:CompanyID", ts)
    a = x.first("cac:PostalAddress", node)
    if a is not None:
        p.address = Address(
            line1=x.str("cbc:StreetName", a),
            line2=x.str("cbc:AdditionalStreetName", a),
            line3=x.str("cac:AddressLine/cbc:Line", a),
            postcode=x.str("cbc:PostalZone", a),
            city=x.str("cbc:CityName", a),
            country=x.str("cac:Country/cbc:IdentificationCode", a),
        )
    c = x.first("cac:Contact", node)
    if c is not None:
        p.contact_name = x.str("cbc:Name", c)
        p.phone = x.str("cbc:Telephone", c)
        p.email = x.str("cbc:ElectronicMail", c)
    if not p.email:
        ep = x.first("cbc:EndpointID", node)
        if ep is not None and ep.get("schemeID") == "EM":
            p.email = "".join(ep.itertext()).strip()
    return p
