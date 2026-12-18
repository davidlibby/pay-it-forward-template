"""Data model. Storage models mirror the Airtable tables; Intake* models are what Claude returns."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

HowMet = Literal["Boardy", "Event", "Partner referral", "Other"]
Status = Literal["active", "pause", "archived"]
Owner = Literal["me", "them"]
CommitmentStatus = Literal["open", "done", "dropped"]
ShareStatus = Literal["drafted", "sent", "edited", "skipped", "deleted"]

# Profile fields Claude may flag as inferred (rather than stated in the transcript).
PROFILE_FIELDS = [
    "name", "email", "company", "role", "location", "how_met", "date_met",
    "what_they_sell", "icp", "wants_to_meet", "topics", "strength", "light_personal",
]


class Contact(BaseModel):
    id: Optional[str] = None
    name: str
    email: Optional[str] = None
    company: Optional[str] = None
    role: Optional[str] = None
    location: Optional[str] = None
    how_met: HowMet = "Other"
    date_met: Optional[date] = None
    what_they_sell: Optional[str] = None
    icp: Optional[str] = None
    wants_to_meet: Optional[str] = None
    topics: list[str] = Field(default_factory=list)
    referral_terms: Optional[str] = None
    strength: int = Field(default=2, ge=1, le=5)
    light_personal: list[str] = Field(default_factory=list)
    inferred_fields: list[str] = Field(default_factory=list)
    status: Status = "active"
    last_touch: Optional[date] = None
    next_eligible: Optional[date] = None
    intake_source: Optional[str] = None
    intake_source_hash: Optional[str] = None


class Commitment(BaseModel):
    id: Optional[str] = None
    contact_id: Optional[str] = None
    owner: Owner
    description: str
    due: Optional[date] = None
    due_inferred: bool = False
    status: CommitmentStatus = "open"
    origin: Literal["intake", "manual"] = "intake"


class Share(BaseModel):
    id: Optional[str] = None
    contact_id: str
    kind: Literal["share", "light_touch"] = "share"
    url: str
    canonical_url: str
    dedupe_key: str
    title: str
    source: Optional[str] = None
    matched_topic: Optional[str] = None
    score: Optional[int] = None
    reason: Optional[str] = None
    paywalled: bool = False
    draft_id: Optional[str] = None
    message_id: Optional[str] = None
    thread_id: Optional[str] = None
    status: ShareStatus = "drafted"
    drafted_at: Optional[datetime] = None
    sent_at: Optional[datetime] = None
    edit_similarity: Optional[float] = None
    reply_received: bool = False
    run_id: Optional[str] = None
    subject: Optional[str] = None
    draft_body: Optional[str] = None  # the text as drafted, to measure your edits


# ---------- What Claude returns from a transcript (structured output) ----------

class IntakeCommitment(BaseModel):
    owner: Owner = Field(description="'me' = the owner (the person running this) promised it; 'them' = the contact promised it")
    description: str
    due: Optional[str] = Field(None, description="YYYY-MM-DD if stated or resolvable; else null")
    due_inferred: bool = Field(description="true if the date was not explicitly stated")


class IntakeExtraction(BaseModel):
    name: str
    email: Optional[str] = None
    company: Optional[str] = None
    role: Optional[str] = None
    location: Optional[str] = None
    how_met: HowMet
    date_met: Optional[str] = Field(None, description="YYYY-MM-DD")
    what_they_sell: Optional[str] = None
    icp: Optional[str] = Field(None, description="Their ideal customer profile")
    wants_to_meet: Optional[str] = Field(None, description="Specific people/roles/companies they want to meet")
    topics: list[str] = Field(description="5-8 search-ready topics or keywords from what they care about")
    commitments: list[IntakeCommitment]
    referral_terms_discussed: Optional[str] = Field(None, description="Only if referral terms were discussed")
    strength: int = Field(description="Relationship strength 1-5")
    strength_reason: str
    light_personal: list[str] = Field(
        description="Light, safe-to-mention personal details (hometown, an event they attended). "
        "Never health, family hardship, finances, politics or religion."
    )
    inferred_fields: list[str] = Field(description="Names of fields inferred rather than stated")
    sensitive_topics_omitted: list[str] = Field(
        description="Categories of sensitive details that were mentioned but deliberately left out"
    )


class MutualFit(BaseModel):
    contact_id: str
    contact_name: str
    reason: str


class MutualFitResult(BaseModel):
    suggestions: list[MutualFit]


# ---------- Monitor ----------

SourceType = Literal["google_news", "web_search", "rss", "substack", "podcast"]


class Candidate(BaseModel):
    """One article/event/episode found for a contact, before scoring."""
    url: str
    canonical_url: str
    title: str
    source: str  # publisher or feed name
    source_url: Optional[str] = None  # publisher homepage, when known (used to find the real article URL)
    source_type: SourceType
    published: Optional[datetime] = None
    snippet: Optional[str] = None
    via_google_news: bool = False  # link still wrapped by Google News (publisher URL unknown)
    paywalled: bool = False


class Scored(BaseModel):
    contact_id: str
    contact_name: str
    candidate: Candidate
    score: int
    reason: str
    matched_topic: Optional[str] = None


class IntroFlag(BaseModel):
    """A news item naming someone a contact wants to meet. Flag only; no draft, no intro."""
    contact_id: str
    contact_name: str
    title: str
    url: str
    note: str


class ItemScore(BaseModel):
    item_id: int
    score: int = Field(description="1-5 relevance to THIS contact's own stated interests")
    reason: str = Field(description="One line: why it would matter to them, citing their interest")
    matched_topic: Optional[str] = Field(None, description="Which of their topics it matches, verbatim")


class IntroMatch(BaseModel):
    item_id: int
    note: str = Field(description="Who/what in the item matches what the contact wants to meet")


class ScoreResult(BaseModel):
    scores: list[ItemScore]
    intro_matches: list[IntroMatch]
