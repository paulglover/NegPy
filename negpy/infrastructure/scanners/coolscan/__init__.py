"""Generic Nikon Coolscan support.

`profiles` is the extension point: adding a scanner means adding a
``CoolscanProfile``, not touching an engine.
"""

from negpy.infrastructure.scanners.coolscan.profiles import (
    CaptureStrategy,
    CoolscanProfile,
    SA21_FRAME_CAPACITY,
    SA30_FRAME_CAPACITY,
    profile_for_model,
)

__all__ = [
    "CaptureStrategy",
    "CoolscanProfile",
    "SA21_FRAME_CAPACITY",
    "SA30_FRAME_CAPACITY",
    "profile_for_model",
]
