"""Airtable schema: one source of truth for table names, field names and types.

Used by scripts/setup_airtable.py (to create the tables) and by the Airtable
store (to map model attributes <-> Airtable field names).
"""

from __future__ import annotations

DATE = {"type": "date", "options": {"dateFormat": {"name": "iso"}}}
DATETIME = {
    "type": "dateTime",
    "options": {
        "dateFormat": {"name": "iso"},
        "timeFormat": {"name": "24hour"},
        "timeZone": "America/New_York",
    },
}
TEXT = {"type": "singleLineText"}
LONG = {"type": "multilineText"}
CHECK = {"type": "checkbox", "options": {"icon": "check", "color": "greenBright"}}
INT = {"type": "number", "options": {"precision": 0}}
DEC = {"type": "number", "options": {"precision": 2}}


def select(*choices: str) -> dict:
    return {"type": "singleSelect", "options": {"choices": [{"name": c} for c in choices]}}


def multi(*choices: str) -> dict:
    return {"type": "multipleSelects", "options": {"choices": [{"name": c} for c in choices]}}


def link(table: str) -> dict:
    return {"type": "multipleRecordLinks", "link_to": table}


INFERABLE = [
    "name", "email", "company", "role", "location", "how_met", "date_met",
    "what_they_sell", "icp", "wants_to_meet", "topics", "strength", "light_personal",
]

# table -> list of (model_attr, airtable_field_name, field_spec). First entry is the primary field.
TABLES: dict[str, list[tuple[str, str, dict]]] = {
    "Contacts": [
        ("name", "Name", TEXT),
        ("email", "Email", {"type": "email"}),
        ("company", "Company", TEXT),
        ("role", "Role", TEXT),
        ("location", "Location", TEXT),
        ("how_met", "How met", select("Boardy", "Event", "Partner referral", "Other")),
        ("date_met", "Date met", DATE),
        ("what_they_sell", "What they sell", LONG),
        ("icp", "ICP", LONG),
        ("wants_to_meet", "Wants to meet", LONG),
        ("topics", "Topics", LONG),  # one per line
        ("referral_terms", "Referral terms", TEXT),
        ("strength", "Strength", {"type": "rating", "options": {"icon": "star", "max": 5, "color": "yellowBright"}}),
        ("light_personal", "Light personal", LONG),  # one per line
        ("inferred_fields", "Inferred fields", multi(*INFERABLE)),
        ("status", "Status", select("active", "pause", "archived")),
        ("last_touch", "Last touch", DATE),
        ("next_eligible", "Next eligible", DATE),
        ("intake_source", "Intake source", TEXT),
        ("intake_source_hash", "Intake source hash", TEXT),
    ],
    "Sources": [
        ("name", "Name", TEXT),
        ("type", "Type", select("rss", "substack", "podcast", "google_news", "web_search")),
        ("url", "URL", {"type": "url"}),
        ("active", "Active", CHECK),
        ("candidates", "Candidates", INT),
        ("kept", "Kept (4-5)", INT),
        ("drafted", "Drafted", INT),
        ("sent", "Sent", INT),
        ("replies", "Replies", INT),
    ],
    "Runs": [
        ("run_id", "Run ID", TEXT),
        ("kind", "Kind", select("intake", "weekly", "monthly", "monitor", "feedback")),
        ("started", "Started", DATETIME),
        ("dry_run", "Dry run", CHECK),
        ("counts", "Counts", LONG),
        ("summary", "Summary", LONG),
    ],
    "Commitments": [
        ("description", "Description", TEXT),
        ("contact_id", "Contact", link("Contacts")),
        ("owner", "Owner", select("me", "them")),
        ("due", "Due", DATE),
        ("due_inferred", "Due inferred", CHECK),
        ("status", "Status", select("open", "done", "dropped")),
        ("origin", "Origin", select("intake", "manual")),
    ],
    "Shares": [
        ("title", "Title", TEXT),
        ("contact_id", "Contact", link("Contacts")),
        ("kind", "Kind", select("share", "light_touch")),
        ("url", "URL", {"type": "url"}),
        ("canonical_url", "Canonical URL", {"type": "url"}),
        ("dedupe_key", "Dedupe key", TEXT),
        ("source", "Source", TEXT),
        ("matched_topic", "Matched topic", TEXT),
        ("score", "Score", INT),
        ("reason", "Reason", LONG),
        ("paywalled", "Paywalled", CHECK),
        ("draft_id", "Draft ID", TEXT),
        ("message_id", "Message ID", TEXT),
        ("thread_id", "Thread ID", TEXT),
        ("status", "Status", select("drafted", "sent", "edited", "skipped", "deleted")),
        ("drafted_at", "Drafted at", DATETIME),
        ("sent_at", "Sent at", DATETIME),
        ("edit_similarity", "Edit similarity", DEC),
        ("reply_received", "Reply received", CHECK),
        ("run_id", "Run ID", TEXT),
        ("subject", "Subject", TEXT),
        ("draft_body", "Draft text", LONG),
    ],
}

# Creation order: linked tables must exist first.
CREATE_ORDER = ["Contacts", "Sources", "Runs", "Commitments", "Shares"]


def field_map(table: str) -> dict[str, str]:
    """model attr -> Airtable field name"""
    return {attr: name for attr, name, _ in TABLES[table]}
