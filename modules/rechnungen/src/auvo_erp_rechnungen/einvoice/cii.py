"""Modell als UN/CEFACT Cross Industry Invoice (CII D16B, EN 16931) für ZUGFeRD und XRechnung.

Reihenfolge der Elemente wie im XSD (übertragen aus `auvoerechnung_model_to_cii`). Leere
Elemente werden weggelassen (PEPPOL-EN16931-R008).
"""

from datetime import date
from decimal import Decimal

from lxml import etree

from .model import EInvoice, Party

NS = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100",
}


def _q(tag: str) -> str:
    prefix, name = tag.split(":")
    return f"{{{NS[prefix]}}}{name}"


def _el(parent, tag: str, text: str | None = None, **attrs) -> etree._Element:
    el = etree.SubElement(parent, _q(tag), {k: v for k, v in attrs.items()})
    if text is not None:
        el.text = text
    return el


def amount(value: Decimal) -> str:
    return f"{value:.2f}"


def quantity(value: Decimal) -> str:
    s = f"{value:.4f}".rstrip("0").rstrip(".")
    return s or "0"


def unit_price(value: Decimal) -> str:
    """Zwei Nachkommastellen, bis zu vier, wenn nötig (z. B. 33.3333)."""
    if value == value.quantize(Decimal("0.01")):
        return f"{value:.2f}"
    s = f"{value:.4f}".rstrip("0")
    return s


def _date(parent, tag: str, value: date, ns: str = "udt") -> None:
    wrapper = _el(parent, tag)
    _el(wrapper, f"{ns}:DateTimeString", value.strftime("%Y%m%d"), format="102")


def _party(parent, tag: str, p: Party) -> None:
    el = _el(parent, tag)
    if p.seller_id:
        _el(el, "ram:ID", p.seller_id)
    _el(el, "ram:Name", p.name)
    if p.legal_id:
        org = _el(el, "ram:SpecifiedLegalOrganization")
        _el(org, "ram:ID", p.legal_id)
    if p.contact is not None:
        c = _el(el, "ram:DefinedTradeContact")
        if p.contact.name:
            _el(c, "ram:PersonName", p.contact.name)
        if p.contact.phone:
            _el(
                _el(c, "ram:TelephoneUniversalCommunication"), "ram:CompleteNumber", p.contact.phone
            )
        if p.contact.email:
            _el(_el(c, "ram:EmailURIUniversalCommunication"), "ram:URIID", p.contact.email)
    addr = _el(el, "ram:PostalTradeAddress")
    if p.postal_code:
        _el(addr, "ram:PostcodeCode", p.postal_code)
    if p.street:
        _el(addr, "ram:LineOne", p.street)
    if p.street2:
        _el(addr, "ram:LineTwo", p.street2)
    if p.city:
        _el(addr, "ram:CityName", p.city)
    _el(addr, "ram:CountryID", p.country)
    if p.endpoint is not None:
        uri = _el(el, "ram:URIUniversalCommunication")
        _el(uri, "ram:URIID", p.endpoint[1], schemeID=p.endpoint[0])
    if p.vat_id:
        _el(_el(el, "ram:SpecifiedTaxRegistration"), "ram:ID", p.vat_id, schemeID="VA")
    if p.tax_number:
        _el(_el(el, "ram:SpecifiedTaxRegistration"), "ram:ID", p.tax_number, schemeID="FC")


def to_cii(m: EInvoice) -> bytes:
    root = etree.Element(_q("rsm:CrossIndustryInvoice"), nsmap=NS)

    ctx = _el(root, "rsm:ExchangedDocumentContext")
    if m.business_process:
        process = _el(ctx, "ram:BusinessProcessSpecifiedDocumentContextParameter")
        _el(process, "ram:ID", m.business_process)
    _el(_el(ctx, "ram:GuidelineSpecifiedDocumentContextParameter"), "ram:ID", m.specification)

    doc = _el(root, "rsm:ExchangedDocument")
    _el(doc, "ram:ID", m.number)
    _el(doc, "ram:TypeCode", m.type_code)
    _date(doc, "ram:IssueDateTime", m.issue_date)
    for subject, content in m.notes:
        note = _el(doc, "ram:IncludedNote")
        _el(note, "ram:Content", content)
        _el(note, "ram:SubjectCode", subject)

    tx = _el(root, "rsm:SupplyChainTradeTransaction")
    for ln in m.lines:
        item = _el(tx, "ram:IncludedSupplyChainTradeLineItem")
        _el(_el(item, "ram:AssociatedDocumentLineDocument"), "ram:LineID", ln.id)
        product = _el(item, "ram:SpecifiedTradeProduct")
        if ln.gtin:
            _el(product, "ram:GlobalID", ln.gtin, schemeID="0160")
        if ln.seller_item_id:
            _el(product, "ram:SellerAssignedID", ln.seller_item_id)
        _el(product, "ram:Name", ln.name)
        if ln.description:
            _el(product, "ram:Description", ln.description)
        agreement = _el(item, "ram:SpecifiedLineTradeAgreement")
        price = _el(agreement, "ram:NetPriceProductTradePrice")
        _el(price, "ram:ChargeAmount", unit_price(ln.net_price))
        delivery = _el(item, "ram:SpecifiedLineTradeDelivery")
        _el(delivery, "ram:BilledQuantity", quantity(ln.quantity), unitCode=ln.unit_code)
        settlement = _el(item, "ram:SpecifiedLineTradeSettlement")
        tax = _el(settlement, "ram:ApplicableTradeTax")
        _el(tax, "ram:TypeCode", "VAT")
        _el(tax, "ram:CategoryCode", ln.category)
        if ln.category != "O":  # nicht steuerbar: ohne Satz (BR-O-05)
            _el(tax, "ram:RateApplicablePercent", amount(ln.rate))
        summation = _el(settlement, "ram:SpecifiedTradeSettlementLineMonetarySummation")
        _el(summation, "ram:LineTotalAmount", amount(ln.net_amount))

    agreement = _el(tx, "ram:ApplicableHeaderTradeAgreement")
    if m.buyer_reference:
        _el(agreement, "ram:BuyerReference", m.buyer_reference)
    _party(agreement, "ram:SellerTradeParty", m.seller)
    _party(agreement, "ram:BuyerTradeParty", m.buyer)
    if m.order_reference:
        order = _el(agreement, "ram:BuyerOrderReferencedDocument")
        _el(order, "ram:IssuerAssignedID", m.order_reference)

    delivery = _el(tx, "ram:ApplicableHeaderTradeDelivery")
    if m.ship_to_country:
        ship_to = _el(delivery, "ram:ShipToTradeParty")
        address = _el(ship_to, "ram:PostalTradeAddress")
        if m.ship_to_postal_code:
            _el(address, "ram:PostcodeCode", m.ship_to_postal_code)
        if m.ship_to_city:
            _el(address, "ram:CityName", m.ship_to_city)
        _el(address, "ram:CountryID", m.ship_to_country)
    event = _el(delivery, "ram:ActualDeliverySupplyChainEvent")
    _date(event, "ram:OccurrenceDateTime", m.delivery_date)

    settlement = _el(tx, "ram:ApplicableHeaderTradeSettlement")
    _el(settlement, "ram:InvoiceCurrencyCode", m.currency)
    if m.payment_means:
        means = _el(settlement, "ram:SpecifiedTradeSettlementPaymentMeans")
        _el(means, "ram:TypeCode", m.payment_means)
        account = _el(means, "ram:PayeePartyCreditorFinancialAccount")
        _el(account, "ram:IBANID", m.iban)
        if m.account_name:
            _el(account, "ram:AccountName", m.account_name)
        if m.bic:
            inst = _el(means, "ram:PayeeSpecifiedCreditorFinancialInstitution")
            _el(inst, "ram:BICID", m.bic)
    for vb in m.vat:
        tax = _el(settlement, "ram:ApplicableTradeTax")
        _el(tax, "ram:CalculatedAmount", amount(vb.tax))
        _el(tax, "ram:TypeCode", "VAT")
        if vb.exemption_reason:
            _el(tax, "ram:ExemptionReason", vb.exemption_reason)
        _el(tax, "ram:BasisAmount", amount(vb.basis))
        _el(tax, "ram:CategoryCode", vb.category)
        if vb.exemption_code:
            _el(tax, "ram:ExemptionReasonCode", vb.exemption_code)
        _el(tax, "ram:RateApplicablePercent", amount(vb.rate))  # auch bei „O“ (BR-DE-14)
    if m.period is not None:
        period = _el(settlement, "ram:BillingSpecifiedPeriod")
        _date(period, "ram:StartDateTime", m.period[0])
        _date(period, "ram:EndDateTime", m.period[1])
    for al in m.allowances:
        charge = _el(settlement, "ram:SpecifiedTradeAllowanceCharge")
        _el(_el(charge, "ram:ChargeIndicator"), "udt:Indicator", "false")
        _el(charge, "ram:ActualAmount", amount(al.amount))
        _el(charge, "ram:Reason", al.reason)
        tax = _el(charge, "ram:CategoryTradeTax")
        _el(tax, "ram:TypeCode", "VAT")
        _el(tax, "ram:CategoryCode", al.category)
        if al.category != "O":
            _el(tax, "ram:RateApplicablePercent", amount(al.rate))
    terms = _el(settlement, "ram:SpecifiedTradePaymentTerms")
    if m.payment_terms:
        _el(terms, "ram:Description", m.payment_terms)
    _date(terms, "ram:DueDateDateTime", m.due_date)

    t = m.totals
    sums = _el(settlement, "ram:SpecifiedTradeSettlementHeaderMonetarySummation")
    _el(sums, "ram:LineTotalAmount", amount(t.line_total))
    if t.allowance_total:
        _el(sums, "ram:AllowanceTotalAmount", amount(t.allowance_total))
    _el(sums, "ram:TaxBasisTotalAmount", amount(t.tax_basis))
    _el(sums, "ram:TaxTotalAmount", amount(t.tax_total), currencyID=m.currency)
    _el(sums, "ram:GrandTotalAmount", amount(t.grand_total))
    if t.prepaid:
        _el(sums, "ram:TotalPrepaidAmount", amount(t.prepaid))
    _el(sums, "ram:DuePayableAmount", amount(t.due_payable))
    for number, issued in m.preceding:
        ref = _el(settlement, "ram:InvoiceReferencedDocument")
        _el(ref, "ram:IssuerAssignedID", number)
        _date(ref, "ram:FormattedIssueDateTime", issued, ns="qdt")

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
