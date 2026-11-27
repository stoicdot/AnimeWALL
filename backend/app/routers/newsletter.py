"""Newsletter request capture; addresses remain pending until double opt-in is configured."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import APIError
from app.database import get_db
from app.models.newsletter import NewsletterSubscriber
from app.schemas.newsletter import NewsletterSubscribeRequest, NewsletterSubscribeResponse

router = APIRouter(prefix="/newsletter", tags=["Newsletter"])


@router.post("", response_model=NewsletterSubscribeResponse, status_code=202)
async def subscribe(payload: NewsletterSubscribeRequest, session: AsyncSession = Depends(get_db)) -> NewsletterSubscribeResponse:
    if not payload.consent:
        raise APIError(400, "CONSENT_REQUIRED", "Consent is required to submit a newsletter request.")
    email = str(payload.email).strip().lower()
    existing = await session.scalar(select(NewsletterSubscriber).where(NewsletterSubscriber.email == email))
    should_commit = False
    if existing is None:
        session.add(NewsletterSubscriber(email=email, status="pending"))
        should_commit = True
    elif existing.status == "unsubscribed":
        existing.status = "pending"
        existing.consented_at = datetime.now(timezone.utc)
        existing.confirmed_at = None
        existing.unsubscribed_at = None
        should_commit = True
    if should_commit:
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
    return NewsletterSubscribeResponse(data={"status": "pending", "message": "Request received. Subscription remains pending until email confirmation is enabled."})
