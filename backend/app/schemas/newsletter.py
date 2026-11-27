"""Newsletter subscription schemas."""
from pydantic import BaseModel, EmailStr, Field


class NewsletterSubscribeRequest(BaseModel):
    email: EmailStr
    consent: bool = Field(description="Must be true to record the requested subscription")


class NewsletterSubscribeResponse(BaseModel):
    data: dict[str, str]
