"""Trusted temporal policy and conservative checks on reported source dates.

Dates in fetched pages are publisher claims, not independently verified truth.
Retrieval time never substitutes for publication time. This module has no clock,
network, LLM, or task-text parser: the controller supplies an explicit policy.
"""
from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import re

from evo_ma.contracts import canonical_json


TEMPORAL_VERSION = "source-time-v1"
DATE_FIELDS = ("published_at", "updated_at", "event_date", "retrieved_at")


def _date_only(value):
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        raise ValueError("Use an ISO calendar date YYYY-MM-DD.")
    return date.fromisoformat(value)


def _reported_date(value):
    """Accept unambiguous calendar dates or timezone-qualified ISO timestamps."""
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ValueError("Invalid reported source date.")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return date.fromisoformat(value)
    # Naive times, relative dates and locale-dependent day/month forms are not
    # silently interpreted. A UTC date boundary is explicit for timestamps.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", value) is None:
        raise ValueError("Reported timestamps require an explicit timezone.")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc).date()


@dataclass(frozen=True)
class TemporalPolicy:
    """Optional trusted startup setting; never accept it from model resume state."""
    as_of: str
    max_age_days: int | None = None
    require_publication_date: bool = False

    def __post_init__(self):
        _date_only(self.as_of)
        if self.max_age_days is not None and (type(self.max_age_days) is not int or not 0 <= self.max_age_days <= 365250):
            raise ValueError("max_age_days must be a nonnegative bounded integer or None.")
        if type(self.require_publication_date) is not bool:
            raise TypeError("require_publication_date must be a trusted boolean.")

    def as_dict(self):
        return {"version": TEMPORAL_VERSION, "as_of": self.as_of,
                "max_age_days": self.max_age_days, "require_publication_date": self.require_publication_date}

    def fingerprint(self):
        return hashlib.sha256(canonical_json(self.as_dict()).encode("utf-8")).hexdigest()


def source_date_metadata(data):
    """An immutable, bounded view of actual tool-receipt fields, not model text."""
    pairs = []
    for name in DATE_FIELDS:
        value = data.get(name)
        if value is None or value == "":
            continue
        pairs.append((name, value if isinstance(value, str) and len(value) <= 128 else "<invalid date metadata>"))
    errors = data.get("date_metadata_errors", [])
    if errors is not None and errors != []:
        # The producer reports an extraction ambiguity; preserve that fact
        # without echoing arbitrary page text as a control instruction.
        pairs.append(("extraction_error", "ambiguous_or_invalid_date_metadata"))
    return tuple(pairs)


def assess_source_time(source, policy):
    """Classify reported dates; 'usable' does not certify content or date truth."""
    if not isinstance(policy, TemporalPolicy):
        raise TypeError("Temporal checks require a trusted TemporalPolicy instance.")
    metadata = dict(getattr(source, "date_metadata", ()))
    parsed, malformed = {}, []
    for name in DATE_FIELDS:
        if name in metadata:
            try:
                parsed[name] = _reported_date(metadata[name])
            except (ValueError, TypeError, OverflowError):
                malformed.append(name)
    reasons = []
    as_of = _date_only(policy.as_of)
    publication, update = parsed.get("published_at"), parsed.get("updated_at")
    # A scheduled event after the cutoff is allowed if publication is available
    # by the cutoff. Actual-occurrence claims still require semantic assessment.
    if malformed or "extraction_error" in metadata:
        status, block = "invalid", True
        reasons.append("INVALID_OR_AMBIGUOUS_DATE_METADATA")
    elif any(value > as_of for value in (publication, update) if value is not None):
        status, block = "future", True
        reasons.append("PUBLICATION_OR_UPDATE_AFTER_CUTOFF")
    elif publication is not None and update is not None and update < publication:
        status, block = "invalid", True
        reasons.append("UPDATE_BEFORE_PUBLICATION")
    elif publication is None:
        status = "unknown"
        block = policy.require_publication_date or policy.max_age_days is not None
        reasons.append("PUBLICATION_DATE_MISSING")
    elif policy.max_age_days is not None and (as_of - publication).days > policy.max_age_days:
        status, block = "stale", True
        reasons.append("PUBLICATION_OLDER_THAN_POLICY_WINDOW")
    else:
        status, block = "usable", False
        reasons.append("REPORTED_DATES_WITHIN_POLICY")
    return {"source_request_id": source.request_id, "source_url": source.url,
            "evidence_event_ids": sorted(source.evidence_event_ids),
            "status": status, "blocks_completion": block, "reasons": reasons,
            "invalid_fields": malformed,
            "reported_dates": metadata, "normalized_dates": {name: value.isoformat() for name, value in parsed.items()},
            "date_truth_verified": False,
            "limitation": "Reported metadata is not independent date verification. Retrieval time is not publication time; event time is not proof of occurrence."}


def temporal_context(policy, context):
    """Bounded trusted policy view; callers must bind its hash into approvals."""
    if policy is None:
        return {}
    if not isinstance(policy, TemporalPolicy):
        raise TypeError("temporal_policy must be a TemporalPolicy or None.")
    from evo_ma.agents.evidence import source_evidence
    sources = source_evidence(context)
    return {"policy": policy.as_dict(), "policy_fingerprint": policy.fingerprint(),
            "sources": [assess_source_time(source, policy) for source in sources[:16]],
            "omitted_source_count": max(0, len(sources) - 16),
            "rule": "Apply this controller policy only to sources actually used. A blocked date check cannot support completion; obtain eligible evidence or explicitly preserve the unresolved requirement. Do not present scheduled or projected outcomes as observed facts."}
