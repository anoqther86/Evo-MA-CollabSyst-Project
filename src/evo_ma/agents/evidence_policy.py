"""Trusted startup evidence settings, separate from model-authored state."""
from datetime import datetime, timezone
from dataclasses import replace
import hashlib

from evo_ma.contracts import canonical_json
from .citation_semantics import SEMANTIC_SCREEN_VERSION
from .temporal_evidence import TemporalPolicy


def resolve_temporal_policy(policy, *, source_mode="web"):
    if policy is None:
        policy = TemporalPolicy(as_of=datetime.now(timezone.utc).date().isoformat())
    if not isinstance(policy, TemporalPolicy):
        raise TypeError('temporal_policy must be a trusted TemporalPolicy or None.')
    if source_mode == "local_only":
        # Supplied materials have no public publisher fetch. Keep their original strict
        # behavior and its fingerprint so a valid, current audited write remains usable.
        return replace(policy, allow_publisher_local_clock=False)
    return policy


def evidence_policy_binding(semantic_screen, temporal_policy):
    if type(semantic_screen) is not bool or not isinstance(temporal_policy, TemporalPolicy):
        raise TypeError('Evidence policy requires a trusted boolean and TemporalPolicy.')
    return {'schema_version': '1', 'semantic_screen': SEMANTIC_SCREEN_VERSION if semantic_screen else None,
            'temporal_policy': temporal_policy.as_dict()}


def evidence_policy_fingerprint(binding):
    return hashlib.sha256(canonical_json(binding).encode('utf-8')).hexdigest()
