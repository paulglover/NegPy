"""Roll recipes are persisted so a resume re-scans at the same quality, and
they validate what they accept. Hardcoding 8-or-16 refused every Coolscan whose
native depth is neither: coolscan3(5) offers "8 or the maximum number of bits
supported by the scanner (10, 12, or 14)", so an LS-50 roll was rejected at
recipe construction, before any hardware was touched."""

import pytest

from negpy.infrastructure.scanners.params import SANE_SAMPLE_DEPTHS
from negpy.services.scanning.roll_service import FineScanRecipe, PreviewScanRecipe

_RECIPE_TYPES = (PreviewScanRecipe, FineScanRecipe)


def _recipe(recipe_type, depth: int):
    return recipe_type(
        dpi=4000,
        depth=depth,
        capture_ir=False,
        autofocus=True,
        samples_per_scan=1,
        auto_exposure=True,
    )


@pytest.mark.parametrize("recipe_type", _RECIPE_TYPES)
@pytest.mark.parametrize("depth", SANE_SAMPLE_DEPTHS)
def test_every_sane_depth_is_accepted(recipe_type, depth: int) -> None:
    assert _recipe(recipe_type, depth).depth == depth


@pytest.mark.parametrize("recipe_type", _RECIPE_TYPES)
def test_ls50_recipe_is_accepted(recipe_type) -> None:
    """14-bit, single-sample, no IR — what an LS-50 can actually deliver."""
    recipe = _recipe(recipe_type, 14)
    assert (recipe.depth, recipe.samples_per_scan, recipe.capture_ir) == (14, 1, False)


@pytest.mark.parametrize("recipe_type", _RECIPE_TYPES)
@pytest.mark.parametrize("depth", [0, 1, 7, 15, 24, 32])
def test_depths_no_scanner_offers_are_rejected(recipe_type, depth: int) -> None:
    with pytest.raises(ValueError, match="depth"):
        _recipe(recipe_type, depth)


@pytest.mark.parametrize("recipe_type", _RECIPE_TYPES)
def test_non_integer_depth_is_rejected(recipe_type) -> None:
    with pytest.raises(ValueError, match="depth"):
        _recipe(recipe_type, 14.0)
