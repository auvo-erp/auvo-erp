"""Auskunft und Löschung: Angebote eines Kunden (seit 0.70)."""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from sqlalchemy import delete, select

from .models import Quote, QuoteAnswer
from .online import WORD, forget_links


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    quotes = list(
        (
            await session.scalars(
                select(Quote).where(Quote.party_id == party_id).order_by(Quote.quote_date)
            )
        ).unique()
    )
    # Angenommene Angebote samt früheren Fassungen gehören zum Geschäft
    by_id = {q.id: q for q in quotes}
    business: set[uuid.UUID] = set()
    for q in quotes:
        current = q if q.status == "accepted" else None
        while current is not None and current.id not in business:
            business.add(current.id)
            current = by_id.get(current.replaces_id)

    answers: dict[uuid.UUID, list[str]] = {}
    for a in await session.scalars(
        select(QuoteAnswer)
        .where(QuoteAnswer.quote_id.in_(list(by_id)))
        .order_by(QuoteAnswer.answered_at)
    ):
        day = core_api.format_date(a.answered_at)
        parts = [f"{WORD[a.status]} von {a.name} am {day}", a.comment]
        answers.setdefault(a.quote_id, []).append(", ".join(p for p in parts if p))

    def retention(q: Quote) -> str:
        if q.finalized_at is None:
            return "none"
        return "letter" if q.id in business else "offer"

    return [
        core_api.PrivacyItem(
            q.id,
            f"Angebot {q.number or '(Entwurf)'}",
            q.quote_date,
            retention(q),
            {
                "Betrag": f"{core_api.format_money(q.total_gross)} €",
                "Betreff": q.subject,
                "Notizen": q.notes,
                "Antwort im Kundenportal": "; ".join(answers.get(q.id, ())),
            },
            files=(core_api.PrivacyFile(q.pdf_file_id, f"Angebot_{q.number}.pdf"),)
            if q.pdf_file_id
            else (),
            entity_type="angebote.quote",
        )
        for q in quotes
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    await forget_links(session, [i.id for i in items])
    await session.execute(delete(Quote).where(Quote.id.in_([i.id for i in items])))
    for f in {f.id for i in items for f in i.files}:
        await core_api.delete_file(session, f)
