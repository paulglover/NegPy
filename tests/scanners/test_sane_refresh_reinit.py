"""coolscan3(5) BUGS: a backend senses its film adapter once, at init — with no
strip in the feeder "the --frame option will not appear at all". Clearing the
device cache without re-running sane.init() therefore leaves frame selection
greyed out after the user loads film, until NegPy itself is restarted."""

from unittest.mock import MagicMock

from negpy.infrastructure.scanners.sane_backend import SaneBackend


def _backend(devices) -> tuple[SaneBackend, MagicMock]:
    fake = MagicMock()
    fake.get_devices.return_value = devices
    backend = SaneBackend()
    backend._sane = fake
    return backend, fake


def test_refresh_reinitializes_sane() -> None:
    backend, fake = _backend([])
    backend.list_devices()
    assert fake.init.call_count == 1

    backend.refresh_devices()

    fake.exit.assert_called_once()
    assert fake.init.call_count == 2


def test_refresh_survives_a_failing_exit() -> None:
    """A wedged backend must not leave refresh permanently broken."""
    backend, fake = _backend([])
    backend.list_devices()
    fake.exit.side_effect = RuntimeError("backend wedged")

    backend.refresh_devices()

    assert fake.init.call_count == 2


def test_refresh_without_a_prior_init_does_not_exit() -> None:
    backend, fake = _backend([])

    backend.refresh_devices()

    fake.exit.assert_not_called()
    assert fake.init.call_count == 1


def test_list_devices_does_not_reinitialize() -> None:
    """Only refresh pays for a re-init; repeat listings stay cached."""
    backend, fake = _backend([])
    backend.list_devices()
    backend._devices_cache = None
    backend.list_devices()

    assert fake.init.call_count == 1
    fake.exit.assert_not_called()
