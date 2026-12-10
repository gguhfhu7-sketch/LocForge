"""Worker thread for AI translation.

BatchProcessor is pure Python; this class moves it off the GUI thread.
All communication happens via Qt signals — the worker never touches UI
objects directly.
"""

from PySide6.QtCore import QObject, QThread, Signal

from core.utils.exceptions import LocForgeError, ProviderCancelledError
from core.utils.logger import get_logger

logger = get_logger("locforge.worker")


class TranslationWorker(QObject):
    """Runs Translator.run() inside a QThread."""

    batchStarted = Signal(int, int, list)      # batch_index, total_batches, segment_ids
    batchDone = Signal(int, int)               # batch_index, total_batches
    segmentResult = Signal(int, str, str)      # segment_id, translated or "", error or ""
    progress = Signal(int, int)                # done, total
    logLine = Signal(str, str)                 # level, message
    finished = Signal(dict)                    # summary
    failed = Signal(str)                       # fatal error message

    def __init__(self, translator, segments):
        super().__init__()
        self.translator = translator
        self.segments = segments
        self._cancelled = False
        # Watchdog fallback + “succeeded so far” counter for the cancel path.
        self._last_progress = (0, len(segments))
        self._succeeded = 0

    def cancel(self):
        self._cancelled = True

    def is_cancelled(self):
        return self._cancelled

    def last_progress(self):
        """(done, total) of the current run — watchdog fallback source."""
        return self._last_progress

    def _track_progress(self, done, total):
        self._last_progress = (done, total)
        self.progress.emit(done, total)

    def _on_result(self, segment_id, translated, error):
        """Forward one segment outcome to the GUI thread.

        The worker never touches the TranslationManager directly; the bridge
        applies the result on the GUI thread (single writer, no races) and
        then pushes aiSegmentResult to the UI.
        """
        if error:
            self.segmentResult.emit(segment_id, "", error)
        else:
            if translated:
                self._succeeded += 1
            self.segmentResult.emit(segment_id, translated or "", "")

    def run(self):
        try:
            summary = self.translator.run(
                self.segments,
                on_result=self._on_result,
                on_progress=self._track_progress,
                on_log=lambda level, message: self.logLine.emit(level, message),
                on_batch_start=lambda idx, total, ids: self.batchStarted.emit(idx, total, ids),
                on_batch_done=lambda idx, total: self.batchDone.emit(idx, total),
                cancel_check=self.is_cancelled,
            )
            self.finished.emit(summary)
        except ProviderCancelledError:
            # Cancelling is NOT an error: report a cancelled summary so the UI
            # shows «لغو شد» and the state never leaks as a failure into the
            # next run.
            logger.info("AI translation cancelled by user.")
            self.finished.emit({
                "total": len(self.segments),
                "succeeded": self._succeeded,
                "failed": 0,
                "failed_segments": {},
                "cancelled": True,
            })
        except LocForgeError as error:
            logger.error(f"AI translation failed: {error.message_fa}")
            self.failed.emit(error.message_fa)
        except Exception as error:  # noqa: BLE001
            logger.exception("Unexpected AI translation failure")
            self.failed.emit(str(error))


class TranslationRunner:
    """Owns the QThread + worker pair for one translation run."""

    def __init__(self, translator, segments):
        self.thread = QThread()
        self.worker = TranslationWorker(translator, segments)
        self.worker.moveToThread(self.thread)

        self.thread.started.connect(self.worker.run)
        self.worker.finished.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)

    def start(self):
        self.thread.start()

    def cancel(self):
        self.worker.cancel()

    def is_running(self) -> bool:
        return self.thread.isRunning()

    def last_progress(self):
        """(done, total) snapshot of the run — safe to call from any thread."""
        return self.worker._last_progress

    # signal passthroughs for the bridge
    @property
    def signals(self):
        return self.worker

    def cleanup(self, max_wait_ms: int = 70000) -> bool:
        """Stop and dispose of the worker/thread pair — SAFELY.

        LF-BUG-006: the old version called ``deleteLater()`` after only a
        3-second wait. An in-flight provider request (timeout up to the
        configured value) does not care about ``quit()`` — the thread was
        still running when its QObject was deleted, which crashes Qt with
        «QThread: Destroyed while thread is still running».

        Now: wait BOUNDED (default 70 s ≥ one provider timeout) for the
        thread to actually finish. If it is somehow STILL running after
        that, the objects are intentionally leaked (the OS reclaims them at
        process exit) instead of deleting a live thread. Returns True when
        the thread was disposed of, False when it was leaked.
        """
        if self.thread.isRunning():
            self.thread.quit()
            if not self.thread.wait(max_wait_ms):
                logger.error(
                    "Translation worker still running after %.0f s; "
                    "objects leaked on purpose to avoid a Qt crash.",
                    max_wait_ms / 1000,
                )
                return False
        self.worker.deleteLater()
        self.thread.deleteLater()
        return True
