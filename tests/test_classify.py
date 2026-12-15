import pytest

from content_analyzer.classify import best_availability, classify

# Invented captions in the styles seen in real saves.
LURES = [
    'Comment "AGENTS" and I\'ll send you the full guide',
    "comment “links” for all 5 papers #ml",
    "Comment ROADMAP to get the free template",
    "follow + comment “@startup” for the link",
    "Comment «REPO» to get the setup",
    'Comment "videos" down below to get all the links',
    "I'll DM you the list if you comment",
    "Link in bio for the application",
    "Links in pinned comment!",
]
THIN = [
    "3 AI projects that got me interviews #ai #career",
    "Send this to a friend! And comment or dm any questions you have",
    "Which one do you use? Let me know in the comments",
]


@pytest.mark.parametrize("caption", LURES)
def test_lures(caption: str) -> None:
    assert classify(caption) == "lure"


@pytest.mark.parametrize("caption", THIN)
def test_thin(caption: str) -> None:
    assert classify(caption) == "thin"


def test_rich_needs_length_and_no_lure() -> None:
    long_text = "Step one: build an eval set before touching prompts. " * 10
    assert classify(long_text) == "rich"
    assert classify(long_text + ' Comment "EVAL" for the template') == "lure"


@pytest.mark.parametrize("caption", [None, "", "   "])
def test_none(caption: str | None) -> None:
    assert classify(caption) == "none"


def test_availability_only_moves_up() -> None:
    assert best_availability("rich", "lure", "none") == "rich"
    assert best_availability("none", "thin") == "thin"
    assert best_availability("lure", "thin") == "lure"
