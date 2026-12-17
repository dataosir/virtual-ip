import pytest

from app.services.status import StatusError, can_transition, validate_transition


def test_happy_path_transitions():
    assert can_transition("produced", "previewed")
    assert can_transition("previewed", "ready_to_upload")
    validate_transition("ready_to_upload", "uploaded", platform_url="https://music.163.com/#/dj?id=1")


def test_uploaded_requires_url():
    with pytest.raises(StatusError, match="platform_url|http"):
        validate_transition("ready_to_upload", "uploaded", platform_url="")


def test_uploaded_rejects_non_http_url():
    with pytest.raises(StatusError, match="http"):
        validate_transition(
            "ready_to_upload", "uploaded", platform_url="ftp://example.com/x"
        )
    with pytest.raises(StatusError, match="http"):
        validate_transition(
            "ready_to_upload", "uploaded", platform_url="not-a-url"
        )


def test_illegal_skip():
    with pytest.raises(StatusError, match="不允许"):
        validate_transition("produced", "uploaded", platform_url="https://x")


def test_same_status_ok():
    validate_transition("previewed", "previewed")
