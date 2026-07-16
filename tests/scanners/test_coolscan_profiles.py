"""The packed capture engine is a wire recording exact to one LS-5000 firmware,
so profile resolution decides whether a device is driven by a replay that will
refuse it or by SANE. The LS-5000/LS-50 model strings also overlap as
substrings, which a naive match gets wrong in the dangerous direction."""

import pytest

from negpy.infrastructure.scanners.coolscan import (
    CaptureStrategy,
    SA21_FRAME_CAPACITY,
    SA30_FRAME_CAPACITY,
    profile_for_model,
)


@pytest.mark.parametrize(
    "model",
    ["LS-5000 ED", "LS 5000 ED", "ls-5000 ed", "Nikon LS-5000 ED"],
)
def test_ls5000_gets_the_packed_replay(model: str) -> None:
    profile = profile_for_model(model)
    assert profile.capture_strategy is CaptureStrategy.PACKED_REPLAY
    assert profile.supports_packed_roll is True
    assert profile.frame_capacity == SA30_FRAME_CAPACITY


@pytest.mark.parametrize("model", ["LS-50 ED", "LS 50 ED", "ls-50 ed"])
def test_ls50_gets_sane_and_never_the_replay(model: str) -> None:
    profile = profile_for_model(model)
    assert profile.capture_strategy is CaptureStrategy.SANE
    assert profile.supports_packed_roll is False
    assert profile.frame_capacity == SA21_FRAME_CAPACITY


def test_ls5000_is_not_captured_by_the_ls50_substring() -> None:
    """ "LS-50" is a substring of "LS-5000". Matching it first would hand the
    LS-5000 the SANE path (a silent downgrade); the reverse would point the
    LS-50 at a replay pinned to another model's firmware."""
    assert profile_for_model("LS-5000 ED").capture_strategy is CaptureStrategy.PACKED_REPLAY
    assert profile_for_model("LS-50 ED").capture_strategy is CaptureStrategy.SANE


@pytest.mark.parametrize("model", ["LS-8000 ED", "LS-40 ED", "LS-2000", "", None])
def test_unknown_coolscan_falls_back_to_sane(model) -> None:
    """An unlisted Coolscan must still scan, and must never reach the replay."""
    profile = profile_for_model(model)
    assert profile.capture_strategy is CaptureStrategy.SANE
    assert profile.supports_packed_roll is False
    assert profile.frame_capacity is None
