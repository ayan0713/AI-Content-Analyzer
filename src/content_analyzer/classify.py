"""Deterministic content-availability classifier (no LLM).

From the 2026 export: about 60% of saves are "comment X and I'll DM you" lures whose caption hides
the real content. Order: none < thin < lure < rich, and an item only ever moves up.
"""

import re

AVAILABILITY_ORDER = {"none": 0, "thin": 1, "lure": 2, "rich": 3}
RICH_MIN_CHARS = 400

_LURE = re.compile(
    r"""
    # Comment "AI" for the links / Comment PLUGIN to get ... / comment "learn" and I'll send
    \b(comment|reply|type|drop)\s+(down\s+)?[“"'‘«]?[\w#@-]+(\s[\w#@-]+){0,2}[”"'’»]?\s+
        (down\s+below\s+|below\s+)?(for|to|and|if|&|below)\b
    | \b(i['’]?ll|i\s+will|we['’]?ll|will)\s+(dm|send|message)\b
    | \bcheck\s+(my|the|your)\s+dms?\b
    | \blinks?\s+(is\s+|are\s+)?in\s+(my\s+|the\s+)?(bio|pinned\s+comments?)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)


def classify(caption: str | None) -> str:
    text = (caption or "").strip()
    if not text:
        return "none"
    if _LURE.search(text):
        return "lure"
    if len(text) >= RICH_MIN_CHARS:
        return "rich"
    return "thin"


def best_availability(*values: str) -> str:
    return max(values, key=lambda v: AVAILABILITY_ORDER[v])
