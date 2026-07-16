"""Per-model Coolscan facts that live SANE capabilities cannot tell us.

Adding a scanner means adding a `CoolscanProfile` here. Everything a device can
report about itself (dpi, depths, IR, multi-sampling, frame capacity) is read
live from SANE instead — a profile only carries what the wire does not say.

Today that is one thing: whether the packed single-pass capture engine can drive
the device. That engine replays a wire recording captured from an LS-5000 on
firmware 1.03 and byte-compares the responses, so it is exact to that one model
and refuses everything else. It can never be parameterised onto another Coolscan;
other models scan through SANE. See `ls5000_single_pass/plan.py`.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class CaptureStrategy(Enum):
    """How a Coolscan's frames are captured."""

    # Packed USB replay of the proven LS-5000 RGBI4x wire plan: one pass,
    # 4x RGB plus an aligned IR plane.
    PACKED_REPLAY = "packed_replay"
    # SANE (`coolscan3`). Whatever the backend exposes for this device.
    SANE = "sane"


# Nikon's roll/strip feeders. The SA-30 exposes 40 addressable slots; the SA-21
# holds a 6-frame strip. Both are transport limits, never an exposure count.
SA30_FRAME_CAPACITY = 40
SA21_FRAME_CAPACITY = 6


@dataclass(frozen=True)
class CoolscanProfile:
    """What a given Coolscan model needs that SANE will not tell us."""

    # Matched case-insensitively against the SANE model string, with spaces
    # normalized to hyphens ("LS 50 ED" and "LS-50 ED" both match "LS-50").
    model_token: str
    capture_strategy: CaptureStrategy
    # Capacity of the feeder this model is used with, when the model implies one.
    # None means "believe whatever SANE reports".
    frame_capacity: Optional[int] = None

    @property
    def supports_packed_roll(self) -> bool:
        return self.capture_strategy is CaptureStrategy.PACKED_REPLAY


# The LS-5000 is the only model the packed engine's recording came from. Every
# other Coolscan — known or not — scans through SANE.
_PROFILES: tuple[CoolscanProfile, ...] = (
    CoolscanProfile("LS-5000", CaptureStrategy.PACKED_REPLAY, SA30_FRAME_CAPACITY),
    CoolscanProfile("LS-50", CaptureStrategy.SANE, SA21_FRAME_CAPACITY),
)

# An unrecognised Coolscan still scans: SANE, capacity from live capabilities.
_FALLBACK = CoolscanProfile("", CaptureStrategy.SANE, None)


def _normalize(model: str) -> str:
    return model.upper().replace(" ", "-")


def profile_for_model(model: Optional[str]) -> CoolscanProfile:
    """Resolve a SANE model string to its profile, longest token first.

    "LS-5000 ED" must not match the "LS-50" profile, so specificity wins over
    declaration order.
    """
    if not model:
        return _FALLBACK
    normalized = _normalize(model)
    matches = [p for p in _PROFILES if _normalize(p.model_token) in normalized]
    if not matches:
        return _FALLBACK
    return max(matches, key=lambda p: len(p.model_token))
