"""Intent classification data models."""

from pydantic import BaseModel


class IntentResult(BaseModel):
    intent: str
    confidence: float
    raw_response: str = ""
