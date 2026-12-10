"""QWebChannel bridge — the single door between the UI (JavaScript) and the
Python core.

Contract with the JS side:
- Every slot takes plain JSON-able arguments and returns a JSON string:
  ``{"success": true, ...payload}`` or ``{"success": false, "error": "..."}``
- Slots are thin: they delegate to ApplicationController and catch every
  exception so a Python error can never crash the UI thread.

Signals (pushed to JS without a request):
- operationLog(level, message)        — live operation log
- aiProgress(done, total)             — batch translation progress
- aiBatchStarted(idx, total, ids) / aiBatchDone(idx, total)
- aiSegmentResult(id, translated, error)
- aiFinished(summary) / aiFailed(message)
- workspaceChanged(state_json)        — full ws state after a project opens
"""

import json

from PySide6.QtCore import QObject, Signal, Slot

from core.application import ApplicationController
from core.utils.exceptions import LocForgeError
from core.utils.logger import get_logger, setup_logging

logger = get_logger("locforge.bridge")


class LocForgeBridge(QObject):

    # ---------------- pushed signals (JS connects to these) ----------------
    operationLog = Signal(str, str)
    aiProgress = Signal(int, int)
    aiBatchStarted = Signal(int, int, list)
    aiBatchDone = Signal(int, int)
    aiSegmentResult = Signal(int, str, str)
    aiFinished = Signal(str)
    aiFailed = Signal(str)
    # LF-BUG-019: the dead aiCancelled signal was removed — cancellation is
    # always communicated through aiFinished(summary with cancelled=true).
    # LF-BUG-029: emitted whenever the native menu (or any non-JS path)
    # changes the open project, so the UI can re-sync its state.
    workspaceChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        setup_logging()
        self.app = ApplicationController()
        self._runner = None
        self._last_ai_summary = None
        self._last_ai_error = None
        # LF-BUG-002: a committed-but-not-yet-started thread still has
        # is_running() == False for a few milliseconds — this flag closes
        # that window for the mutation guard. Set on the GUI thread before
        # start(), cleared on the GUI thread in the finish/fail handlers.
        self._run_active = False
        # ids of the segments the CURRENT run was started with — the finish
        # handler reconciles the processor's summary against the real entry
        # states for exactly these ids, so the numbers the UI shows always
        # agree with the file statistics.
        self._run_target_ids = []

    # ------------------------------------------------------------ helpers
    def _ok(self, payload=None) -> str:
        data = {"success": True}
        if payload:
            data.update(payload)
        return json.dumps(data, ensure_ascii=False)

    def _err(self, error, fallback="خطای ناشناخته") -> str:
        message = getattr(error, "message_fa", None) or str(error) or fallback
        logger.error(f"Bridge error: {message}")
        return json.dumps({"success": False, "error": message}, ensure_ascii=False)

    def _ensure_no_active_run(self) -> None:
        """LF-BUG-002 guard: file/project data must not change under a run.

        Segment results are applied to the CURRENTLY loaded translation
        manager. Switching files/projects mid-run made results for file A
        land in file B (and be persisted). The UI keeps switchers disabled
        while a run is active; this is the core-side guarantee that the
        same mistake can never corrupt data even if some other path slips
        through.
        """
        if getattr(self, "_run_active", False) or (
            self._runner is not None and self._runner.is_running()
        ):
            raise LocForgeError(
                "در حین اجرای ترجمه نمی‌توان فایل یا پروژه را عوض کرد؛ "
                "صبر کن ترجمه تمام/لغو شود و دوباره تلاش کن.",
                "Cannot switch files or projects while a translation run is active.",
            )

    # ================================================================ files
    @Slot(result=str)
    def select_file(self) -> str:
        """Open the OS file dialog (GUI thread) and load the file."""
        from PySide6.QtWidgets import QFileDialog

        try:
            self._ensure_no_active_run()
            path, _ = QFileDialog.getOpenFileName(
                None,
                "انتخاب فایل متنی بازی",
                "",
                "Text Files (*.txt);;All Files (*)",
            )
            if not path:
                return self._ok({"cancelled": True})

            data = self.app.select_file(path)
            # Never ship the full content to JS; preview only.
            data.pop("lines", None)
            data.pop("content", None)
            self.operationLog.emit("info", f"فایل انتخاب شد: {data['metadata']['name']}")
            return self._ok(data)
        except LocForgeError as error:
            return self._err(error)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def reload_file_with_encoding(self, encoding: str) -> str:
        """Re-read the current file with a manually chosen encoding."""
        try:
            current = self.app.file_manager.get_current_file()
            if current is None:
                raise LocForgeError("فایلی برای تغییر کدگذاری وجود ندارد.", "No file loaded.")
            path = current["path"]
            if not path:
                raise LocForgeError(
                    "این فایل از پروژه بارگذاری شده و مسیر اصلی در دسترس نیست.",
                    "Project-loaded file has no source path.",
                )
            data = self.app.select_file(path, encoding=encoding)
            data.pop("lines", None)
            data.pop("content", None)
            self.operationLog.emit("info", f"فایل با کدگذاری {encoding} دوباره خوانده شد.")
            return self._ok(data)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def confirm_file(self) -> str:
        try:
            self.app.confirm_file()
            self.operationLog.emit("info", "فایل تأیید شد.")
            return self._ok({"message": "فایل تأیید شد و آماده تحلیل است."})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def cancel_file(self) -> str:
        try:
            self._ensure_no_active_run()
            self.app.cancel_file()
            self.operationLog.emit("info", "انتخاب فایل لغو و فضای کاری بازنشانی شد.")
            return self._ok({"message": "بازنشانی انجام شد."})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def get_file_state(self) -> str:
        try:
            current = self.app.file_manager.get_current_file()
            if current is None:
                return self._ok({"loaded": False})
            metadata = current["metadata"]
            return self._ok({
                "loaded": True,
                "confirmed": self.app.is_file_confirmed(),
                "analyzed": self.app.translations.has_entries(),
                "metadata": metadata.to_dict(),
                "path": current["path"],
            })
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    # ============================================================= analysis
    @Slot(result=str)
    def analyze_file(self) -> str:
        try:
            self._ensure_no_active_run()
            result = self.app.analyze_file()
            self.operationLog.emit(
                "info",
                f"تحلیل انجام شد: {result['translatable_count']} خط قابل ترجمه از "
                f"{result['total_lines']} خط.",
            )
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    # =========================================================== segments
    @Slot(result=str)
    def get_segments(self) -> str:
        try:
            return self._ok({"segments": self.app.get_segments()})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(int, result=str)
    def get_segment(self, segment_id: int) -> str:
        try:
            entry = self.app.translations.entries_by_id.get(segment_id)
            if entry is None:
                raise LocForgeError(f"خط با شناسه {segment_id} پیدا نشد.", "Segment not found.")
            return self._ok({"segment": entry})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(int, str, result=str)
    def update_translation(self, segment_id: int, translated_text: str) -> str:
        try:
            result = self.app.update_translation(segment_id, translated_text)
            entry = result["entry"]
            return self._ok({
                "segment": entry,
                "warnings": result["validation"]["warnings"],
                "statistics": self.app.get_statistics(),
            })
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(int, str, bool, result=str)
    def force_update_translation(self, segment_id: int, translated_text: str, force: bool) -> str:
        """Save even with warnings (placeholder errors stay blocking)."""
        try:
            result = self.app.update_translation(segment_id, translated_text, force=force)
            return self._ok({
                "segment": result["entry"],
                "warnings": result["validation"]["warnings"],
                "statistics": self.app.get_statistics(),
            })
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(int, result=str)
    def reset_translation(self, segment_id: int) -> str:
        try:
            self.app.reset_translation(segment_id)
            return self._ok({"statistics": self.app.get_statistics()})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(int, result=str)
    def apply_duplicate(self, segment_id: int) -> str:
        try:
            applied = self.app.apply_duplicate(segment_id)
            return self._ok({
                "applied": applied,
                "statistics": self.app.get_statistics(),
            })
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def get_translation_statistics(self) -> str:
        try:
            return self._ok({"statistics": self.app.get_statistics()})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, str, bool, result=str)
    def search_segments(self, query: str, scope: str = "both", case_sensitive: bool = False) -> str:
        try:
            results = self.app.search(query or "", scope or "both", bool(case_sensitive))
            return self._ok({"ids": [e["id"] for e in results], "count": len(results)})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, str, result=str)
    def filter_segments(self, status: str = "all", query: str = "") -> str:
        try:
            results = self.app.filter_entries(status or "all", query or "")
            return self._ok({"ids": [e["id"] for e in results], "count": len(results)})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    # ============================================================== export
    @Slot(str, result=str)
    def choose_output_path(self, suggested_name: str) -> str:
        """Ask the user where to save the translated file (GUI thread)."""
        try:
            from PySide6.QtWidgets import QFileDialog

            path, _ = QFileDialog.getSaveFileName(
                None,
                "ذخیره فایل ترجمه‌شده",
                suggested_name or "output_translated.txt",
                "Text Files (*.txt);;All Files (*)",
            )
            if not path:
                return self._ok({"cancelled": True})
            return self._ok({"path": path})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def export_preview(self) -> str:
        try:
            preview = self.app.export_preview()
            return self._ok(preview)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def save_output(self, output_path: str) -> str:
        try:
            summary = self.app.save_output(output_path)
            self.operationLog.emit(
                "info",
                f"فایل خروجی ساخته شد: {summary['path']} ({summary['changed_lines']} خط تغییر کرده).",
            )
            return self._ok({"summary": summary})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    # ============================================================= project
    @Slot(result=str)
    def save_project(self) -> str:
        """Open a save dialog and store the project there."""
        try:
            from PySide6.QtWidgets import QFileDialog

            path, _ = QFileDialog.getSaveFileName(
                None,
                "ذخیره پروژه LocForge",
                "project.locforge.json",
                "LocForge Project (*.locforge.json)",
            )
            if not path:
                return self._ok({"cancelled": True})
            result = self.app.save_project(path)
            self.operationLog.emit("info", f"پروژه ذخیره شد: {result['path']}")
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def save_project_current(self) -> str:
        """Quick save: update the currently open project in place.

        Falls back to the dialog flow when the project has no path yet.
        """
        try:
            if not self.app.project.project_path:
                return self.save_project()
            result = self.app.save_project(self.app.project.project_path)
            self.operationLog.emit(
                "info",
                f"پروژه ذخیره شد: {result['name']} — "
                f"{result['statistics']['translated']} از {result['statistics']['total']} خط",
            )
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def save_project_as(self) -> str:
        """«Save as» — pick a new file (and name) for the current project."""
        try:
            from PySide6.QtWidgets import QFileDialog

            suggested = (self.app.project.project_name or "project") + ".locforge.json"
            path, _ = QFileDialog.getSaveFileName(
                None,
                "ذخیره پروژه با نام جدید",
                suggested,
                "LocForge Project (*.locforge.json)",
            )
            if not path:
                return self._ok({"cancelled": True})
            result = self.app.save_project_as(path)
            self.operationLog.emit("info", f"پروژه با نام جدید ذخیره شد: {result['path']}")
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def rename_project(self, new_name: str) -> str:
        try:
            result = self.app.rename_project((new_name or "").strip())
            self.operationLog.emit("info", f"پروژه به «{result['name']}» تغییر نام یافت.")
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, bool, result=str)
    def delete_project(self, path: str, delete_file: bool = True) -> str:
        try:
            self.app.delete_project(path, delete_file=bool(delete_file))
            self.operationLog.emit("warning", f"پروژه حذف شد: {path}")
            return self._ok({"deleted": True, "path": path})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def list_projects(self) -> str:
        try:
            return self._ok({"projects": self.app.list_projects()})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def get_start_state(self) -> str:
        try:
            return self._ok(self.app.get_start_state())
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def close_project(self) -> str:
        """Close the workspace and return to the start screen state."""
        try:
            self._ensure_no_active_run()
            self.app.close_project()
            self.operationLog.emit("info", "پروژه بسته شد؛ به صفحه شروع برگشتید.")
            return self._ok({"message": "پروژه بسته شد."})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    # ---------------------------------------------------- wizard helpers
    @Slot(result=str)
    def browse_source_file(self) -> str:
        """Native «pick the game text file» dialog for the new-project wizard."""
        try:
            from PySide6.QtWidgets import QFileDialog

            path, _ = QFileDialog.getOpenFileName(
                None,
                "انتخاب فایل بازی یا فایل متنی قابل ترجمه",
                "",
                "Text Files (*.txt);;All Files (*)",
            )
            if not path:
                return self._ok({"cancelled": True})
            return self._ok({"path": path})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def browse_project_save_path(self, default_name: str) -> str:
        """Native «where should the project be saved» dialog for the wizard."""
        try:
            from PySide6.QtWidgets import QFileDialog

            suggested = (default_name or "project").strip() or "project"
            path, _ = QFileDialog.getSaveFileName(
                None,
                "مسیر ذخیره پروژه",
                suggested + ".locforge.json",
                "LocForge Project (*.locforge.json)",
            )
            if not path:
                return self._ok({"cancelled": True})
            return self._ok({"path": path})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def preview_source_file(self, path: str) -> str:
        """Load metadata + preview of a file WITHOUT switching workspace.

        Used by the wizard so the user can check encoding/size before the
        project is actually created.
        """
        try:
            result = self.app.file_manager.parser.read_file(path)
            metadata = result["metadata"]
            preview_limit = int(self.app.settings.get("preview_line_limit", 100))
            self.operationLog.emit(
                "info",
                f"بررسی فایل: {metadata.name} ({metadata.line_count} خط، کدگذاری {metadata.encoding})",
            )
            return self._ok({
                "path": result["path"],
                "preview": "".join(result["lines"][:preview_limit]),
                "preview_truncated": metadata.line_count > preview_limit,
                "metadata": metadata.to_dict(),
            })
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def create_project(self, payload_json: str) -> str:
        """Create a project from the wizard payload and enter its workspace."""
        try:
            self._ensure_no_active_run()
            payload = json.loads(payload_json or "{}")
            data = self.app.create_project(
                payload.get("name", ""),
                payload.get("save_path", ""),
                payload.get("source_file", ""),
                payload.get("source_lang", ""),
                payload.get("target_lang", ""),
                payload.get("description", ""),
            )
            data.pop("content", None)
            self.operationLog.emit(
                "info",
                f"پروژه «{data['project_name']}» ساخته شد — "
                f"{data['statistics']['total']} متن قابل ترجمه شناسایی شد.",
            )
            return self._ok(data)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def open_project(self) -> str:
        try:
            self._ensure_no_active_run()
            from PySide6.QtWidgets import QFileDialog

            path, _ = QFileDialog.getOpenFileName(
                None,
                "باز کردن پروژه LocForge",
                "",
                "LocForge Project (*.locforge.json);;All Files (*)",
            )
            if not path:
                return self._ok({"cancelled": True})
            data = self.app.load_project(path)
            data.pop("content", None)
            self.operationLog.emit("info", f"پروژه باز شد: {data['project_name']}")
            return self._ok(data)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def new_project(self) -> str:
        """Legacy reset kept for compatibility — now fully closes the project."""
        try:
            self._ensure_no_active_run()
            self.app.close_project()
            self.operationLog.emit("info", "فضای کاری جدید آماده شد.")
            return self._ok({"message": "پروژه جدید آماده است."})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def get_project_state(self) -> str:
        try:
            return self._ok(self.app.project_state())
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def get_recent_projects(self) -> str:
        try:
            return self._ok({"recent": self.app.settings.get("recent_projects", [])})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def open_recent_project(self, path: str) -> str:
        try:
            self._ensure_no_active_run()
            data = self.app.load_project(path)
            data.pop("content", None)
            return self._ok(data)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    # ============================================================= AI
    @Slot(result=str)
    def get_ai_settings(self) -> str:
        try:
            status = self.app.provider_status()
            return self._ok(status)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, str, result=str)
    def save_api_key(self, provider: str, api_key: str) -> str:
        try:
            result = self.app.save_api_key(provider, api_key)
            if result.get("ok"):
                self.operationLog.emit("info", result["message"])
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def delete_api_key(self, provider: str) -> str:
        try:
            result = self.app.delete_api_key(provider)
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def update_ai_settings(self, settings_json: str) -> str:
        try:
            data = json.loads(settings_json or "{}")
            result = self.app.update_ai_settings(data)
            self.operationLog.emit("info", "تنظیمات هوش مصنوعی به‌روزرسانی شد.")
            return self._ok(result)
        except json.JSONDecodeError:
            return self._err(ValueError("داده تنظیمات JSON معتبر نیست."))
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def test_ai_connection(self) -> str:
        try:
            result = self.app.test_ai_connection()
            level = "info" if result.get("ok") else "error"
            self.operationLog.emit(level, f"تست اتصال: {result.get('message', '')}")
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def list_ai_models(self) -> str:
        try:
            result = self.app.list_ai_models()
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def start_ai_translation(self) -> str:
        """Start batch AI translation in a worker thread."""
        try:
            if self._runner and self._runner.is_running():
                return self._err(
                    LocForgeError("یک عملیات ترجمه در حال اجراست؛ ابتدا آن را لغو کن.")
                )
            if not self.app.translations.has_entries():
                raise LocForgeError(
                    "ابتدا فایل را تحلیل کن تا خطوط قابل ترجمه آماده شوند.",
                    "Analyze a file first.",
                )
            # Pre-flight: fail FAST with a clear Persian message instead of
            # spinning up a thread that dies inside the provider.
            if not self.app.provider_manager.has_api_key(
                self.app.settings.get("provider", "openai")
            ):
                raise LocForgeError(
                    "کلید API ثبت نشده است؛ ابتدا در بخش «سرویس‌های هوش مصنوعی» "
                    "کلید را وارد و ذخیره کن.",
                    "API key is not configured.",
                )

            from workers.translation_worker import TranslationRunner

            # خطوط در انتظار + خطوط ناموفق (برای «تلاش مجدد» واقعی)؛ اگر
            # هیچ‌کدام نبود، کل فایل هدف است.
            pending = self.app.translations.get_pending_entries()
            failed = self.app.translations.get_failed_entries()
            target = (pending + failed) or self.app.translations.entries
            if not target:
                return self._ok({"message": "خط ترجمه‌نشده‌ای وجود ندارد.", "nothing_to_do": True})

            # Reset the REAL entries (not copies!) so the UI counters drop the
            # old «N ناموفق» the moment a retry starts.
            self.app.translations.reset_failed_to_pending([e["id"] for e in failed])

            # De-duplicate by id: two dicts sharing an id would make the
            # processor count one line twice (or lose it), and every result
            # dict is keyed by id anyway.
            deduped = []
            seen_ids = set()
            for entry in target:
                if entry["id"] in seen_ids:
                    continue
                seen_ids.add(entry["id"])
                deduped.append(entry)
            target = deduped
            segments = [dict(e) for e in target]

            # Snapshot for the finish-time reconciliation.
            self._run_target_ids = [e["id"] for e in target]

            # Stale outcome of a PREVIOUS run must never leak into this one.
            self._last_ai_summary = None
            self._last_ai_error = None

            self._runner = TranslationRunner(self.app.translator, segments)
            worker = self._runner.worker
            worker.segmentResult.connect(self._on_segment_result)
            worker.progress.connect(self.aiProgress)
            worker.batchStarted.connect(self.aiBatchStarted)
            worker.batchDone.connect(self.aiBatchDone)
            worker.logLine.connect(self.operationLog)
            worker.finished.connect(self._on_ai_finished)
            worker.failed.connect(self._on_ai_failed)

            # Thousands of per-segment disk writes during a run are wasteful;
            # the bridge persists at batch boundaries (cancel) and at the
            # finish/failure handlers instead. Manual edits during a run are
            # blocked at the core level (results must not land in a changed
            # file).
            self.app._ws_write_through = False
            self._run_active = True

            self._runner.start()
            self.operationLog.emit(
                "info", f"ترجمه هوش مصنوعی آغاز شد ({len(segments)} خط)."
            )
            return self._ok({"started": True, "count": len(segments)})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def cancel_ai_translation(self) -> str:
        try:
            if self._runner and self._runner.is_running():
                self._runner.cancel()
                self.operationLog.emit("warning", "درخواست لغو ترجمه ثبت شد؛ پس از پایان بچ جاری متوقف می‌شود.")
                # Save whatever batches already completed before the stop.
                try:
                    if self.app.ws_path:
                        self.app.ws_save()
                except Exception as error:  # noqa: BLE001
                    logger.warning(f"Workspace save on cancel failed: {error}")
                return self._ok({"cancelling": True})
            return self._ok({"message": "عملیاتی در حال اجرا نیست."})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def get_ai_run_state(self) -> str:
        """Source of truth for the UI watchdog: is a translation running?

        The UI normally learns about start/end via signals; this slot gives
        it a signal-independent fallback so a lost signal can never leave
        the interface stuck in "translating..." forever. The outcome of a
        finished run (summary or error) is delivered once, then cleared.
        ``progress`` keeps the RUN-level (done, total) scale so the UI never
        mixes it up with whole-file statistics.
        """
        try:
            running = bool(self._runner and self._runner.is_running())
            payload = {"running": running, "run_target": len(self._run_target_ids)}
            if self._runner is not None:
                done, total = self._runner.last_progress()
                payload["progress"] = {"done": done, "total": total}
            if not running:
                if self._last_ai_summary is not None:
                    payload["finished_summary"] = self._last_ai_summary
                    self._last_ai_summary = None
                if self._last_ai_error:
                    payload["last_error"] = self._last_ai_error
                    self._last_ai_error = None
            return self._ok(payload)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    def _on_segment_result(self, segment_id, translated, error):
        # LF-BUG-002 hardening: a result emitted by an OLD worker (a run
        # that already ended) must never be applied — sender() identifies
        # the emitting worker; anything but the current runner's worker is
        # stale by definition. sender() is None for direct test calls.
        sender = self.sender()
        if (
            sender is not None
            and self._runner is not None
            and sender is not self._runner.worker
        ):
            logger.warning(
                f"Stale AI result for segment {segment_id} from a finished run ignored."
            )
            return
        self.app.apply_ai_result(segment_id, translated or None, error or None)
        self.aiSegmentResult.emit(segment_id, translated or "", error or "")

    def _on_ai_finished(self, summary):
        self._run_active = False
        summary = self._reconcile_summary(summary)
        summary["statistics"] = self.app.get_statistics()
        # Restore write-through (an AI run may have disabled it) BEFORE any
        # persistence, and flush the accumulated results to disk right away.
        self.app._ws_write_through = True
        try:
            if self.app.ws_path:
                self.app.ws_save()
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Workspace save after AI run failed: {error}")
        self._last_ai_summary = summary
        self.aiFinished.emit(json.dumps(summary, ensure_ascii=False))

    def _reconcile_summary(self, summary):
        """Rebuild the run summary from the REAL entry states.

        The processor counts outcomes as it streams them, but its counters
        and the file can disagree (a result for an id that no longer exists
        after a file switch, an empty translation that one side counted as a
        success, an older processor build losing lines, ...). The entries in
        the TranslationManager are the single source of truth: every target
        id is now translated / failed / pending and the summary must say
        exactly that — otherwise the UI shows «۸۰ ناموفق» next to a file
        that has ۶۸.
        """
        try:
            target_ids = list(self._run_target_ids or [])
            if not target_ids:
                return summary
            entries_by_id = self.app.translations.entries_by_id
            succeeded = failed = unprocessed = 0
            failed_segments = {}
            for segment_id in target_ids:
                entry = entries_by_id.get(segment_id)
                if entry is None:
                    # File switched or entry vanished mid-run: not translated
                    # and not failed — honestly «unprocessed».
                    unprocessed += 1
                    continue
                status = entry.get("status")
                if status == "translated":
                    succeeded += 1
                elif status == "failed":
                    failed += 1
                    failed_segments[segment_id] = entry.get("error") or "خطای نامشخص."
                else:
                    unprocessed += 1
            summary = dict(summary)
            summary.update({
                "total": len(target_ids),
                "succeeded": succeeded,
                "failed": failed,
                "unprocessed": unprocessed,
                "failed_segments": failed_segments,
            })
        except Exception:  # noqa: BLE001 — reconciliation must never crash the finish path
            logger.exception("Summary reconciliation failed; using processor summary")
        return summary

    def _on_ai_failed(self, message):
        self._run_active = False
        self._last_ai_error = message
        # Restore write-through and keep whatever was translated before the
        # failure.
        self.app._ws_write_through = True
        try:
            if self.app.ws_path:
                self.app.ws_save()
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Workspace save after AI failure: {error}")
        self.aiFailed.emit(message)

    # ========================================================= settings
    @Slot(result=str)
    def get_settings(self) -> str:
        try:
            return self._ok({"settings": self.app.settings.as_dict()})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def update_settings(self, settings_json: str) -> str:
        try:
            data = json.loads(settings_json or "{}")
            allowed = {
                "auto_save_project", "preview_line_limit", "window_geometry",
                "manual_encoding", "projects_root", "continue_last_project",
            }
            for key, value in data.items():
                if key in allowed:
                    self.app.settings.set(key, value)
            self.app.settings.save()
            return self._ok({"message": "تنظیمات ذخیره شد."})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    # ============================================================= logs
    @Slot(result=str)
    def get_logs(self) -> str:
        try:
            from core.utils.logger import get_recent_logs

            return self._ok({"logs": get_recent_logs(200)})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def clear_logs(self) -> str:
        try:
            from core.utils.logger import clear_memory_logs

            clear_memory_logs()
            return self._ok({"message": "گزارش‌ها پاک شد."})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def get_log_path(self) -> str:
        try:
            from core.utils.logger import log_path

            return self._ok({"path": log_path()})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def get_supported_encodings(self) -> str:
        try:
            from core.formats.encoding_detector import list_supported_encodings

            return self._ok({"encodings": list_supported_encodings()})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    def shutdown(self):
        # Best-effort autosave so «ادامه کار از آخرین وضعیت» always holds.
        try:
            self.app.autosave_current_project()
        except Exception:  # noqa: BLE001
            pass
        if self._runner:
            self._runner.cancel()
            # LF-BUG-006: never delete a QThread that is still running.
            # cleanup() now waits (bounded) for the worker to finish after
            # cancellation and returns False when it is STILL alive — in
            # that case the objects are intentionally leaked (process exit
            # reclaims them) because deleteLater on a running thread aborts
            # Qt with «QThread: Destroyed while thread is still running».
            self._runner.cleanup()

    # ==================================================== workspace slots
    @Slot(str, result=str)
    def ws_create_project(self, name: str) -> str:
        """Create a project from ONLY a name and enter its workspace."""
        try:
            self._ensure_no_active_run()
            state = self.app.ws_create_project(name)
            self.operationLog.emit(
                "info",
                f"پروژه «{state['project']['name']}» ساخته شد؛ وارد فضای کاری شدید.",
            )
            return self._ok(state)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def ws_open_project(self, path: str) -> str:
        try:
            self._ensure_no_active_run()
            state = self.app.ws_open_project(path)
            label = "وارد شد" if not state.get("imported") else "به فضای کاری جدید منتقل شد"
            self.operationLog.emit(
                "info", f"پروژه «{state['project']['name']}» {label}."
            )
            # LF-BUG-029: when the caller is the NATIVE MENU (no JS round
            # trip), the UI never learns about the new project. Push the
            # full workspace state so JS applies it — the normal UI path
            # applies the same payload twice (idempotent, harmless).
            self.workspaceChanged.emit(json.dumps(state, ensure_ascii=False))
            return self._ok(state)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def ws_browse_project(self) -> str:
        """Native dialog: pick project.json (new) or .locforge.json (old)."""
        try:
            from PySide6.QtWidgets import QFileDialog

            path, _ = QFileDialog.getOpenFileName(
                None,
                "باز کردن پروژه LocForge",
                "",
                "LocForge Project (project.json *.locforge.json);;All Files (*)",
            )
            if not path:
                return self._ok({"cancelled": True})
            return self._ok({"path": path})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def ws_get_state(self) -> str:
        try:
            return self._ok(self.app.ws_state())
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def ws_browse_add_files(self) -> str:
        """Native MULTI file picker for adding files to the project."""
        try:
            paths = self.app.ws_browse_add_files()
            if not paths:
                return self._ok({"cancelled": True})
            return self._ok({"paths": paths})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def ws_add_files(self, paths_json: str) -> str:
        try:
            self._ensure_no_active_run()
            paths = json.loads(paths_json or "[]")
            if not isinstance(paths, list):
                raise ValueError("paths must be a list")
            state = self.app.ws_add_files(paths)
            if state.get("added"):
                names = "، ".join(f["name"] for f in state["added"])
                self.operationLog.emit("info", f"{len(state['added'])} فایل افزوده شد: {names}")
            for failure in state.get("errors", []):
                self.operationLog.emit(
                    "error", f"افزودن {failure['path']} ناموفق بود: {failure['error']}"
                )
            return self._ok(state)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def ws_open_file(self, file_id: str) -> str:
        """Switch to another project file (previous file is saved first)."""
        try:
            self._ensure_no_active_run()
            result = self.app.ws_open_file(file_id)
            self.operationLog.emit(
                "info",
                f"فایل «{result['file']['name']}» باز شد — "
                f"{result['statistics']['total']} خط قابل ترجمه.",
            )
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def ws_remove_file(self, file_id: str) -> str:
        try:
            self._ensure_no_active_run()
            state = self.app.ws_remove_file(file_id)
            self.operationLog.emit(
                "warning",
                f"فایل «{state.get('removed')}» و همه ترجمه‌هایش حذف شد.",
            )
            return self._ok(state)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def ws_reanalyze_file(self, file_id: str) -> str:
        try:
            self._ensure_no_active_run()
            state = self.app.ws_reanalyze_file(file_id)
            stats = state.get("file", {}).get("stats", {})
            self.operationLog.emit(
                "info",
                f"تحلیل مجدد انجام شد: {stats.get('total', 0)} خط قابل ترجمه "
                f"({stats.get('translated', 0)} ترجمه حفظ شد).",
            )
            return self._ok(state)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def ws_reload_file_encoding(self, encoding: str) -> str:
        try:
            self._ensure_no_active_run()
            result = self.app.ws_reload_file_encoding(encoding)
            self.operationLog.emit(
                "info", f"فایل فعال با کدگذاری {encoding} دوباره خوانده شد."
            )
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def ws_save(self) -> str:
        try:
            result = self.app.ws_save()
            stats = result["statistics"]
            self.operationLog.emit(
                "info",
                f"پروژه ذخیره شد: {result['name']} — "
                f"{stats['translated']} از {stats['total']} خط ترجمه‌شده.",
            )
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def ws_close(self) -> str:
        try:
            self._ensure_no_active_run()
            self.app.ws_close()
            self.operationLog.emit("info", "پروژه بسته شد؛ به صفحه شروع برگشتید.")
            return self._ok({"message": "پروژه بسته شد."})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def ws_rename(self, new_name: str) -> str:
        try:
            result = self.app.ws_rename((new_name or "").strip())
            self.operationLog.emit(
                "info", f"پروژه به «{result['name']}» تغییر نام یافت."
            )
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def ws_save_as(self, new_name: str) -> str:
        try:
            result = self.app.ws_save_as((new_name or "").strip())
            self.operationLog.emit(
                "info",
                f"کپی مستقل پروژه ساخته شد: {result['name']} ({result['path']})",
            )
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, bool, result=str)
    def ws_delete_project(self, path: str, delete_data: bool = True) -> str:
        try:
            self._ensure_no_active_run()
            self.app.ws_delete_project(path, delete_data=bool(delete_data))
            self.operationLog.emit("warning", f"پروژه حذف شد: {path}")
            return self._ok({"deleted": True})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def ws_recent(self) -> str:
        try:
            return self._ok({"projects": self.app.ws_recent_projects()})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(result=str)
    def ws_browse_projects_root(self) -> str:
        try:
            from PySide6.QtWidgets import QFileDialog

            path = QFileDialog.getExistingDirectory(
                None, "انتخاب پوشه ذخیره پروژه‌ها", ""
            )
            if not path:
                return self._ok({"cancelled": True})
            return self._ok({"path": path})
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def ws_set_projects_root(self, path: str) -> str:
        try:
            result = self.app.ws_set_projects_root(path)
            self.operationLog.emit(
                "info", f"پوشه پیش‌فرض پروژه‌ها: {result['projects_root']}"
            )
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)

    @Slot(str, result=str)
    def ws_export_to_project_dir(self, file_id: str) -> str:
        """Export a file into <project>/exports/ with one click."""
        try:
            result = self.app.ws_export_into_project(file_id or None)
            summary = result["summary"]
            self.operationLog.emit(
                "info",
                f"خروجی ساخته شد: {summary['path']} ({summary['changed_lines']} خط تغییر کرده).",
            )
            return self._ok(result)
        except Exception as error:  # noqa: BLE001
            return self._err(error)
