"""Central translation state.

Holds the entries for the loaded file and every operation the UI performs
on them:

- load / reset (from TextAnalyzer output)
- manual edit with validation + placeholder protection round-trip
- AI results application (batch callback)
- status transitions (pending → translated / failed, re-editable)
- search (source and translation), filter by status
- statistics and progress
- duplicate reuse: apply an existing translation to a duplicate line

The manager never touches files or the network.
"""

from core.translation.placeholder_protector import PlaceholderProtector
from core.translation.translation_validator import TranslationValidator
from core.utils.exceptions import TranslationError, ValidationError
from core.utils.logger import get_logger

logger = get_logger("locforge.translation")

STATUS_PENDING = "pending"
STATUS_TRANSLATED = "translated"
STATUS_FAILED = "failed"


class TranslationManager:

    def __init__(self):
        self.entries = []
        self.entries_by_id = {}
        self.entries_by_line = {}
        self.source_metadata = {}
        self.protector = PlaceholderProtector()
        self.validator = TranslationValidator()

    # ------------------------------------------------------------ state
    @property
    def segments(self):
        """Dict view kept for compatibility with the first version."""
        return [dict(e) for e in self.entries]

    def load_entries(self, entries, source_metadata=None):
        """Load analyzed entries; placeholders are protected immediately."""
        self.entries = []
        self.entries_by_id = {}
        self.entries_by_line = {}
        self.source_metadata = source_metadata or {}
        for entry in entries:
            if hasattr(entry, "to_dict"):
                data = entry.to_dict()
            else:
                data = dict(entry)
            protection = self.protector.protect(data["original"])
            data["protected_text"] = protection["protected_text"]
            data["placeholders"] = protection["placeholders"]
            data.setdefault("translated", "")
            data.setdefault("status", STATUS_PENDING)
            data.setdefault("error", "")
            self.entries.append(data)
            self.entries_by_id[data["id"]] = data
            self.entries_by_line[data["line_number"]] = data
        logger.info(f"{len(self.entries)} translatable lines loaded.")
        return self.entries

    def reset(self):
        self.entries = []
        self.entries_by_id = {}
        self.entries_by_line = {}
        self.source_metadata = {}

    def has_entries(self):
        return bool(self.entries)

    # -------------------------------------------------------- translate
    def update_translation(self, segment_id, translated_text, force=False):
        """Manual translation update. Raises ValidationError on failure.

        LF-BUG-009: when ``force`` accepts a translation whose placeholder
        restore failed, that error is KEPT on the entry (the UI shows it and
        the export page warns) instead of being overwritten with "".
        """
        entry = self.entries_by_id.get(segment_id)
        if entry is None:
            raise TranslationError(f"خط با شناسه {segment_id} پیدا نشد.")

        validation = self.validator.validate(entry, translated_text)
        if not validation["valid"] and not force:
            raise ValidationError("؛ ".join(validation["errors"]), details=validation)

        restore_error = None
        try:
            final_translation = self.protector.restore(
                translated_text, entry["placeholders"]
            )
        except ValueError as error:
            if force:
                # Manual override: keep the text as typed, flag the problem.
                final_translation = translated_text
                restore_error = str(error)
            else:
                raise ValidationError(str(error)) from error

        entry["translated"] = final_translation
        entry["status"] = STATUS_TRANSLATED
        entry["error"] = restore_error or ""
        if validation["warnings"]:
            warning_text = "؛ ".join(validation["warnings"])
            entry["error"] = (
                f"{restore_error}؛ {warning_text}" if restore_error else warning_text
            )
        logger.info(f"Segment {segment_id} translation saved manually.")
        return {"entry": entry, "validation": validation}

    def apply_ai_result(self, segment_id, translated_text, error=None):
        """Batch callback: never raises; records failures for retry/review."""
        entry = self.entries_by_id.get(segment_id)
        if entry is None:
            logger.warning(f"AI result for unknown segment {segment_id} ignored.")
            return False

        # None OR empty string both mean «the model gave nothing usable».
        # Counting "" as a success here while the bridge/summary treated it
        # as a failure made the summary and the file stats disagree.
        if not translated_text:
            entry["status"] = STATUS_FAILED
            entry["error"] = error or "مدل برای این خط پاسخ خالی داد."
            logger.warning(f"Segment {segment_id} failed: {entry['error']}")
            return False

        # AI results are pre-validated by the response validator; a final
        # multiset check catches anything that slipped through. It MUST run
        # against the ORIGINAL line (LF-BUG-003): comparing the protected
        # source here made every correct translation that keeps its
        # placeholders look like an «extra Placeholder» error — the file was
        # fine while the UI reported failures.
        check = self.protector.validate_restored(entry["original"], translated_text)
        entry["translated"] = translated_text
        entry["status"] = STATUS_TRANSLATED
        entry["error"] = "" if check["valid"] else "؛ ".join(check["errors"])
        return True

    def mark_failed(self, segment_id, error):
        entry = self.entries_by_id.get(segment_id)
        if entry is not None:
            entry["status"] = STATUS_FAILED
            entry["error"] = error

    def reset_failed_to_pending(self, segment_ids=None):
        """Flip failed entries back to pending (used by «تلاش مجدد»).

        Called on the REAL manager entries by the bridge when a retry run
        starts, so the UI error counters reflect reality immediately instead
        of showing stale failures while the retry is running. Unknown ids are
        ignored; ``None`` resets every failed entry.
        """
        count = 0
        for entry in self.entries:
            if entry["status"] != STATUS_FAILED:
                continue
            if segment_ids is not None and entry["id"] not in segment_ids:
                continue
            entry["status"] = STATUS_PENDING
            entry["error"] = ""
            count += 1
        if count:
            logger.info(f"{count} failed entries reset to pending for retry.")
        return count

    def reset_translation(self, segment_id):
        entry = self.entries_by_id.get(segment_id)
        if entry is None:
            raise TranslationError(f"خط با شناسه {segment_id} پیدا نشد.")
        entry["translated"] = ""
        entry["status"] = STATUS_PENDING
        entry["error"] = ""

    def apply_duplicate_source(self, segment_id, force=True):
        """Copy the translation of the first identical line onto this one."""
        entry = self.entries_by_id.get(segment_id)
        if entry is None or not entry.get("is_duplicate"):
            return False
        source = self.entries_by_line.get(entry["duplicate_of"])
        if source is None:
            # duplicate_of stores a LINE number, not an id
            for candidate in self.entries:
                if candidate["line_number"] == entry["duplicate_of"]:
                    source = candidate
                    break
        if source is None or not source.get("translated"):
            return False
        if entry["status"] == STATUS_TRANSLATED and not force:
            return False
        entry["translated"] = source["translated"]
        entry["status"] = STATUS_TRANSLATED
        entry["error"] = ""
        return True

    # ------------------------------------------------- search & filter
    def search(self, query, scope="both", case_sensitive=False):
        """Return matching entries. scope: original | translated | both."""
        if not query:
            return list(self.entries)
        needle = query if case_sensitive else query.lower()
        results = []
        for entry in self.entries:
            haystacks = []
            if scope in ("original", "both"):
                haystacks.append(entry["original"])
            if scope in ("translated", "both"):
                haystacks.append(entry.get("translated") or "")
            for haystack in haystacks:
                hay = haystack if case_sensitive else haystack.lower()
                if needle in hay:
                    results.append(entry)
                    break
        return results

    def filter_entries(self, status=None, query=None, scope="both", case_sensitive=False):
        entries = self.entries
        if status and status != "all":
            entries = [e for e in entries if e["status"] == status]
        if query:
            entries = [e for e in self.search(query, scope, case_sensitive) if e in entries]
        return entries

    # ------------------------------------------------------ statistics
    def get_statistics(self):
        total = len(self.entries)
        translated = sum(1 for e in self.entries if e["status"] == STATUS_TRANSLATED)
        failed = sum(1 for e in self.entries if e["status"] == STATUS_FAILED)
        pending = total - translated - failed
        percent = round(translated / total * 100, 1) if total else 0.0
        with_placeholders = sum(1 for e in self.entries if e["placeholders"])
        duplicates = sum(1 for e in self.entries if e.get("is_duplicate"))
        return {
            "total": total,
            "translated": translated,
            "pending": pending,
            "failed": failed,
            "percent": percent,
            "with_placeholders": with_placeholders,
            "duplicates": duplicates,
            "total_chars": sum(len(e.get("translated") or "") for e in self.entries),
        }

    def get_translated_entries(self):
        return [e for e in self.entries if e["status"] == STATUS_TRANSLATED and e["translated"]]

    def get_pending_entries(self):
        return [e for e in self.entries if e["status"] == STATUS_PENDING]

    def get_failed_entries(self):
        return [e for e in self.entries if e["status"] == STATUS_FAILED]
