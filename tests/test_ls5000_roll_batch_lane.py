"""A roll preview/scan owns the shared batch lane like every other roll-wide
action, so it can't run concurrently with Batch Analysis or Auto Crop All (both
would drive the scanner and the render pipeline at once), and the HUD's abort
button reaches the worker's hardware-safe stop instead of doing nothing."""

import gc
from unittest.mock import MagicMock, patch

from negpy.desktop.controller import AppController
from negpy.desktop.session import AppState, DesktopSessionManager
from negpy.desktop.workers.ls5000_roll_worker import RollProgress
from negpy.services.rendering.preview_manager import PreviewManager


class TestLS5000RollBatchLane:
    def setup_method(self) -> None:
        self.session = MagicMock(spec=DesktopSessionManager)
        self.session.state = AppState()
        self.session.repo = MagicMock()
        self.session.asset_model = MagicMock()
        with (
            patch("negpy.desktop.controller.RenderWorker") as render_worker,
            patch("negpy.desktop.controller.PreviewManager") as preview_manager,
        ):
            render_worker.return_value = MagicMock()
            preview_manager.side_effect = lambda: MagicMock(spec=PreviewManager)
            self.controller = AppController(self.session)

        # The worker owns the hardware; this suite covers the controller's lane
        # bookkeeping only.
        self.controller.ls5000_roll_worker = MagicMock()
        self.controller._begin_ls5000_roll_power_assertion = MagicMock()
        self.controller._release_ls5000_roll_power_assertion = MagicMock()

    def teardown_method(self) -> None:
        for thread in (
            self.controller.render_thread,
            self.controller.export_thread,
            self.controller.thumb_thread,
            self.controller.norm_thread,
            self.controller.discovery_thread,
            self.controller.preview_load_thread,
            self.controller.scan_thread,
        ):
            if thread is not None and thread.isRunning():
                thread.quit()
                thread.wait()
        del self.controller
        gc.collect()

    def test_preview_claims_and_releases_the_lane(self) -> None:
        self.controller.start_ls5000_roll_preview(MagicMock())
        assert self.controller._active_batch == "ls5000_roll"

        self.controller._on_ls5000_roll_preview_ready("token", MagicMock())
        assert self.controller._active_batch is None

    def test_scan_claims_and_releases_the_lane(self) -> None:
        self.controller.start_ls5000_roll_scan(MagicMock())
        assert self.controller._active_batch == "ls5000_roll"

        completion = MagicMock()
        completion.rgb_paths = ()
        self.controller._on_ls5000_roll_finished(completion)
        assert self.controller._active_batch is None

    def test_worker_failure_releases_the_lane(self) -> None:
        self.controller.start_ls5000_roll_scan(MagicMock())

        self.controller._on_ls5000_roll_error(MagicMock())

        assert self.controller._active_batch is None

    def test_second_roll_operation_is_refused_while_one_runs(self) -> None:
        self.controller.start_ls5000_roll_scan(MagicMock())
        requested = []
        self.controller.ls5000_roll_preview_requested.connect(requested.append)

        self.controller.start_ls5000_roll_preview(MagicMock())

        assert requested == []

    def test_other_batches_are_refused_while_a_roll_runs(self) -> None:
        self.controller.start_ls5000_roll_scan(MagicMock())

        assert self.controller._batch_busy("Batch Analysis") is True

    def test_progress_drives_the_shared_lane_and_the_sidebar(self) -> None:
        shared: list[tuple] = []
        scanner: list[object] = []
        self.controller.batch_progress.connect(lambda *a: shared.append(a))
        self.controller.ls5000_roll_progress.connect(scanner.append)

        progress = RollProgress(completed=3, total=12, message="Frame 3 of 12")
        self.controller._on_ls5000_roll_progress(progress)

        assert shared == [(3, 12, "Frame 3 of 12")]
        assert scanner == [progress]

    def test_abort_asks_for_a_hardware_safe_stop(self) -> None:
        self.controller.start_ls5000_roll_scan(MagicMock())

        self.controller.abort_active_batch()

        self.controller.ls5000_roll_worker.request_stop.assert_called_once()
