"""URL canonicalisation and platform identity (ADR-004).

Every capture path calls `canonicalize` first, so the same post shared from the app, the browser
or the export always maps to the same item.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = {"igsh", "igshid", "s", "t", "si", "fbclid", "ref", "ref_src", "ref_url"}

_IG_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com"}
_X_HOSTS = {
    "x.com",
    "www.x.com",
    "mobile.x.com",
    "twitter.com",
    "www.twitter.com",
    "mobile.twitter.com",
}

# /p/<code>/, /reel/<code>/, /reels/<code>/, /tv/<code>/, optionally after /<username>/.
# /share/... links are redirects whose code is NOT a post shortcode, so they never match.
_IG_PATH = re.compile(r"^/(?:(?!share/)[A-Za-z0-9._]+/)?(p|reel|reels|tv)/([A-Za-z0-9_-]+)/?$")
_X_PATH = re.compile(r"^/(?:([A-Za-z0-9_]{1,15})|i(?:/web)?)/status(?:es)?/(\d+)")

_IG_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_IG_EPOCH_MS = 1314220021721


class InvalidUrlError(ValueError):
    pass


@dataclass(frozen=True)
class CanonicalUrl:
    platform: str  # instagram | x | web
    url: str
    platform_item_id: str | None
    item_type: str | None  # reel | post | tweet | link


def canonicalize(raw_url: str) -> CanonicalUrl:
    raw_url = raw_url.strip()
    parts = urlsplit(raw_url)
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        raise InvalidUrlError(f"not an http(s) URL: {raw_url!r}")
    host = parts.hostname.lower()
    path = parts.path or "/"

    if host in _IG_HOSTS:
        m = _IG_PATH.match(path)
        if m:
            kind, code = m.groups()
            item_type = "post" if kind == "p" else "reel"
            segment = "p" if kind == "p" else "reel"
            return CanonicalUrl(
                "instagram", f"https://www.instagram.com/{segment}/{code}/", code, item_type
            )
        # e.g. an unexpanded /share/... link: keep it, identity resolved later.
        return CanonicalUrl("instagram", f"https://www.instagram.com{_trim(path)}", None, None)

    if host in _X_HOSTS:
        m = _X_PATH.match(path)
        if m:
            user, tweet_id = m.groups()
            who = user or "i"
            return CanonicalUrl("x", f"https://x.com/{who}/status/{tweet_id}", tweet_id, "tweet")
        return CanonicalUrl("x", f"https://x.com{_trim(path)}", None, None)

    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k.lower() not in TRACKING_PARAMS and not k.lower().startswith("utm_")
        ]
    )
    netloc = host if parts.port is None else f"{host}:{parts.port}"
    return CanonicalUrl("web", urlunsplit(("https", netloc, _trim(path), query, "")), None, "link")


def _trim(path: str) -> str:
    trimmed = path.rstrip("/")
    return trimmed or "/"


def instagram_published_at(shortcode: str) -> datetime | None:
    """Post time encoded in an Instagram shortcode: media id >> 23 is ms since the IG epoch.

    Only standard 11-character (or shorter) codes are decoded; longer codes are not plain media ids.
    """
    if not shortcode or len(shortcode) > 11:
        return None
    media_id = 0
    for ch in shortcode:
        idx = _IG_ALPHABET.find(ch)
        if idx < 0:
            return None
        media_id = media_id * 64 + idx
    ms = (media_id >> 23) + _IG_EPOCH_MS
    try:
        return datetime.fromtimestamp(ms / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
