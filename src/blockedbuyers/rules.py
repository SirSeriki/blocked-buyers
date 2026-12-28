"""Decides who was blocked and who can still be reached. No network calls."""

from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

# HubSpot's reason codes for refusing a marketing email, as returned by the events
# API. These three come from the account's own settings, not from the person's choice.
REASONS = {
    "RECIPIENT_FATIGUE_SUPPRESSED": "Already had too many marketing emails that period",
    "NON_MARKETABLE_CONTACT": "Not set as a marketing contact",
    "GRAYMAIL_SUPPRESSED": "Hadn't opened recent emails, so HubSpot treated them as unengaged",
}

RAISED_AT = "recent_conversion_date"
CONTACT_PROPERTIES = [
    "email",
    "firstname",
    "lastname",
    "hubspot_owner_id",
    "hs_email_optout",
    "notes_last_contacted",
    "recent_conversion_event_name",
    RAISED_AT,
]


@dataclass(frozen=True)
class Buyer:
    contact_id: str
    email: str
    name: str
    owner_id: str
    asked_for: str
    asked_on: str
    blocked_on: str
    times_blocked: int
    reason_code: str
    reason: str

    def as_row(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Report:
    raised: int
    blocked: int
    opted_out: int
    already_contacted: int
    no_date: int
    reachable: list[Buyer]

    def by_reason(self) -> Counter:
        return Counter(b.reason_code for b in self.reachable)


def to_time(value) -> datetime | None:
    """HubSpot dates arrive as ISO text or as milliseconds since 1970."""
    if value in (None, ""):
        return None
    text = str(value)
    if text.isdigit():
        return datetime.fromtimestamp(int(text) / 1000, UTC)
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def blocks_by_email(events: list[dict]) -> dict[str, list[tuple[datetime, str]]]:
    """Group workflow emails HubSpot refused to send, oldest first."""
    out: dict[str, list[tuple[datetime, str]]] = {}
    for event in events:
        # Campaign blasts are supposed to be capped. Only automated follow-ups matter here.
        if event.get("appName") != "Workflow" or event.get("suppressedReason") not in REASONS:
            continue
        email = (event.get("recipient") or "").strip().lower()
        if email:
            out.setdefault(email, []).append((to_time(event["created"]), event["suppressedReason"]))
    for blocks in out.values():
        blocks.sort()
    return out


def find_blocked(contacts: list[dict], events: list[dict]) -> Report:
    blocks = blocks_by_email(events)
    blocked = opted_out = contacted = no_date = 0
    reachable = []
    for contact in contacts:
        props = contact["properties"]
        mine = blocks.get((props.get("email") or "").strip().lower())
        if not mine:
            continue
        raised_at = to_time(props.get(RAISED_AT))
        if raised_at is None:
            no_date += 1  # can't prove the block followed the request, so don't claim it
            continue
        after = [b for b in mine if b[0] >= raised_at]
        if not after:
            continue
        blocked += 1
        first_block, code = after[0]
        if props.get("hs_email_optout") == "true":
            opted_out += 1
            continue
        last_contact = to_time(props.get("notes_last_contacted"))
        if last_contact and last_contact >= raised_at:
            contacted += 1
            continue
        reachable.append(
            Buyer(
                contact_id=contact["id"],
                email=props["email"],
                name=f"{props.get('firstname') or ''} {props.get('lastname') or ''}".strip(),
                owner_id=props.get("hubspot_owner_id") or "",
                asked_for=props.get("recent_conversion_event_name") or "Unknown form",
                asked_on=raised_at.date().isoformat(),
                blocked_on=first_block.date().isoformat(),
                times_blocked=len(after),
                reason_code=code,
                reason=REASONS[code],
            )
        )
    reachable.sort(key=lambda b: (b.asked_on, b.contact_id), reverse=True)
    return Report(len(contacts), blocked, opted_out, contacted, no_date, reachable)
