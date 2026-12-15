from datetime import UTC, datetime

import pytest

from content_analyzer.urls import InvalidUrlError, canonicalize, instagram_published_at

_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def fake_shortcode(when: datetime) -> str:
    """Build an Instagram-style shortcode whose media id encodes `when`."""
    ms = int(when.timestamp() * 1000) - 1314220021721
    media_id = (ms << 23) | 12345
    code = ""
    while media_id:
        media_id, r = divmod(media_id, 64)
        code = _ALPHABET[r] + code
    return code


@pytest.mark.parametrize(
    ("raw", "url", "item_id", "item_type"),
    [
        (
            "https://www.instagram.com/reel/AbC_123-xyz/?igsh=MTIz",
            "https://www.instagram.com/reel/AbC_123-xyz/",
            "AbC_123-xyz",
            "reel",
        ),
        (
            "https://instagram.com/reels/AbC_123-xyz",
            "https://www.instagram.com/reel/AbC_123-xyz/",
            "AbC_123-xyz",
            "reel",
        ),
        (
            "https://www.instagram.com/some.user/p/AbC_123-xyz/?utm_source=ig_web",
            "https://www.instagram.com/p/AbC_123-xyz/",
            "AbC_123-xyz",
            "post",
        ),
        (
            "HTTPS://WWW.INSTAGRAM.COM/p/AbC_123-xyz/#comments",
            "https://www.instagram.com/p/AbC_123-xyz/",
            "AbC_123-xyz",
            "post",
        ),
    ],
)
def test_instagram_urls(raw: str, url: str, item_id: str, item_type: str) -> None:
    c = canonicalize(raw)
    assert (c.platform, c.url, c.platform_item_id, c.item_type) == (
        "instagram",
        url,
        item_id,
        item_type,
    )


def test_instagram_share_link_has_no_id_yet() -> None:
    c = canonicalize("https://www.instagram.com/share/reel/BAabc123/?igsh=xyz")
    assert c.platform == "instagram"
    assert c.platform_item_id is None
    assert c.url == "https://www.instagram.com/share/reel/BAabc123"


@pytest.mark.parametrize(
    "raw",
    [
        "https://twitter.com/someone/status/1800000000000000001?s=20&t=abc",
        "https://mobile.twitter.com/someone/status/1800000000000000001",
        "https://x.com/someone/status/1800000000000000001/photo/1",
        "https://X.com/someone/status/1800000000000000001#m",
    ],
)
def test_x_urls(raw: str) -> None:
    c = canonicalize(raw)
    assert c.platform == "x"
    assert c.platform_item_id == "1800000000000000001"
    assert c.url == "https://x.com/someone/status/1800000000000000001"
    assert c.item_type == "tweet"


def test_x_web_status_link() -> None:
    c = canonicalize("https://x.com/i/web/status/1800000000000000001")
    assert c.platform_item_id == "1800000000000000001"


def test_web_urls_strip_tracking_only() -> None:
    c = canonicalize(
        "http://Example.com/jobs/ai-intern/?utm_source=x&ref=abc&id=42&fbclid=zzz#apply"
    )
    assert (c.platform, c.url, c.platform_item_id) == (
        "web",
        "https://example.com/jobs/ai-intern?id=42",
        None,
    )


@pytest.mark.parametrize("raw", ["not a url", "ftp://example.com/x", "https://"])
def test_invalid_urls(raw: str) -> None:
    with pytest.raises(InvalidUrlError):
        canonicalize(raw)


def test_published_at_round_trips_through_shortcode() -> None:
    when = datetime(2026, 3, 14, 15, 9, 26, tzinfo=UTC)
    code = fake_shortcode(when)
    assert len(code) == 11
    assert instagram_published_at(code) == when


@pytest.mark.parametrize("code", ["", "A" * 12, "abc!def"])
def test_published_at_rejects_odd_codes(code: str) -> None:
    assert instagram_published_at(code) is None
