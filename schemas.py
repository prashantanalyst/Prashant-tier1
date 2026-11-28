from typing import Optional
from pydantic import BaseModel, Field, field_validator

PLATFORMS = ["Google", "LinkedIn", "X", "YouTube", "Instagram", "WhatsApp", "Facebook", "Email", "Threads"]


class ProspectRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=300)

    @field_validator("query")
    @classmethod
    def clean(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("query too short")
        return v


class Location(BaseModel):
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None

    def label(self) -> str:
        return ", ".join(p for p in (self.city, self.country) if p)


class QueryIntent(BaseModel):
    interest: str
    audience: str
    location: Location
    target_type: str = "individual"  # individual | business
    keywords: list[str] = Field(default_factory=list)  # interest synonyms used for relevance
    role_terms: list[str] = Field(default_factory=list)  # e.g. owner, founder (professional audiences)
    location_terms: list[str] = Field(default_factory=list)  # e.g. DC, Washington, D.C.
    source: str = "llm"  # llm | fallback


class SocialLink(BaseModel):
    platform: str
    link: str


class Prospect(BaseModel):
    name: str
    location: Optional[str] = None
    social_link: list[SocialLink]


class ProspectResponse(BaseModel):
    success: bool = True
    query: str
    total_prospects: int
    prospects: list[Prospect]
