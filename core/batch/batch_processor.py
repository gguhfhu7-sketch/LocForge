"""Batch processor — runs the whole AI translation loop.

Flow per batch:
1. Protect placeholders for every segment (already stored on the segment).
2. Build the numbered prompt.
3. Call the provider (with API-level retries + cancellation checks).
4. Parse/validate the numbered response and restore placeholders.
5. Apply valid translations through the callback; collect failures.
6. Retry failed segments individually (item-level retries).
7. Report progress after each batch.

The processor is UI-agnostic: it talks through callbacks and a cancel flag,
so it can run inside a QThread without touching Qt objects.
"""

from core.batch.batch_manager import BatchManager
from core.batch.retry_manager import RetryManager, retry_failed_items
from core.translation.prompt_builder import PromptBuilder
from core.translation.response_validator import ResponseValidator
from core.utils.exceptions import ProviderCancelledError
from core.utils.logger import get_logger

logger = get_logger("locforge.batch")


class BatchProcessor:

    def __init__(
        self,
        batch_size: int = BatchManager.DEFAULT_BATCH_SIZE,
        max_retries: int = 2,
        max_item_retry_rounds: int = 2,
        system_prompt: str = None,
    ):
        self.batch_manager = BatchManager(batch_size)
        self.retry_manager = RetryManager(max_retries=max_retries)
        self.prompt_builder = PromptBuilder(system_prompt)
        self.response_validator = ResponseValidator()
        self.max_item_retry_rounds = max_item_retry_rounds

    def run(
        self,
        segments,
        translate_fn,
        on_result=None,
        on_batch_start=None,
        on_batch_done=None,
        on_progress=None,
        on_log=None,
        cancel_check=None,
    ):
        """Translate *segments* in batches.

        *translate_fn(texts: list[str]) -> str*  — the provider call.
        *on_result(segment_id, translated, error)* — applied per segment.
        *on_progress(done, total)* — after each batch.
        *on_log(level, message)* — operation log lines for the UI.
        *cancel_check()* — returns True when the user cancelled.

        Returns a summary dict.
        """
        log = on_log or (lambda level, message: None)
        cancel_check = cancel_check or (lambda: False)

        # Duplicate ids collapse the dict-keyed ledgers below (translations /
        # failed_summary are {segment_id: ...}), so a duplicated id made the
        # summary lose lines: 180 segments could report succeeded+failed < 180.
        # De-duplicate once, up front, and keep the first occurrence.
        deduped = []
        seen_ids = set()
        for segment in segments:
            segment_id = segment["id"]
            if segment_id in seen_ids:
                log("warning", f"خط تکراری با شناسه {segment_id} از صف ترجمه حذف شد.")
                continue
            seen_ids.add(segment_id)
            deduped.append(segment)
        if len(deduped) != len(segments):
            log(
                "warning",
                f"{len(segments) - len(deduped)} خط تکراری نادیده گرفته شد؛ "
                f"{len(deduped)} خط یکتا ترجمه می‌شود.",
            )
        segments = deduped

        total = len(segments)
        done = 0
        succeeded = 0
        failed_summary = {}
        cancelled = False
        # LF-BUG-014: count the batches that actually finished processing.
        # Reporting stats['total_batches'] here made a cancelled run claim
        # 100% batch completion.
        processed_batches = 0
        batches = self.batch_manager.create_batches(segments)
        stats = self.batch_manager.get_batch_statistics(batches)

        log("info", f"شروع ترجمه هوش مصنوعی: {total} خط در {stats['total_batches']} بچ (اندازه بچ: {stats['batch_size']})")

        for batch in batches:
            if cancel_check():
                log("warning", "عملیات ترجمه توسط کاربر لغو شد.")
                break

            batch_ids = batch.ids()
            protected_map = {}
            texts = []
            for segment in batch.segments:
                protected = segment.get("protected_text") or segment["original"]
                protected_map[segment["id"]] = protected
                texts.append(protected)

            if on_batch_start:
                on_batch_start(batch.index + 1, stats["total_batches"], batch_ids)
            log("info", f"بچ {batch.index + 1} از {stats['total_batches']} ارسال شد ({len(batch)} خط).")

            response_text = None
            try:
                response_text = self.retry_manager.call_with_retries(
                    lambda: translate_fn(texts),
                    cancel_check=cancel_check,
                    on_retry=lambda attempt, error, wait: log(
                        "warning",
                        f"خطای موقت API در بچ {batch.index + 1} (تلاش {attempt}): {error} — {wait:.1f} ثانیه صبر...",
                    ),
                )
            except ProviderCancelledError:
                # لغو کاربر یک خطا نیست: بچ جاری را ناموفق علامت نزن؛ خطوطش
                # pending می‌مانند و در اجرای بعدی دوباره ترجمه می‌شوند.
                log("warning", "عملیات ترجمه توسط کاربر لغو شد.")
                cancelled = True
                break
            except Exception as error:  # noqa: BLE001
                # پیام فارسی خطا را ترجیح بده؛ str(error) برای خطاهای
                # LocForge متن انگلیسی را برمی‌گرداند و در رابط کاربری فارسی
                # نباید متن انگلیسی خام نمایش داده شود.
                message = getattr(error, "message_fa", None) or str(error)
                log("error", f"خطای API در بچ {batch.index + 1}: {message}")
                for segment_id in batch_ids:
                    failed_summary[segment_id] = message
                    if on_result:
                        on_result(segment_id, None, message)
                    done += 1
                if on_progress:
                    on_progress(done, total)
                continue

            # NOTE: no cancel check here on purpose — the response is already
            # paid for; applying it is instant. Cancellation takes effect at
            # the top of the next batch (and inside provider calls).
            validated = self.response_validator.validate_batch_response(
                response_text, batch.segments, protected_map
            )
            for problem in validated["problems"]:
                log("warning", f"مشکل در پاسخ بچ {batch.index + 1}: {problem}")

            for segment_id, translated in validated["translations"].items():
                if on_result:
                    on_result(segment_id, translated, None)
                succeeded += 1
                done += 1
            for segment_id, error in validated["failed"].items():
                failed_summary[segment_id] = error

            # Item-level retry for segments the model damaged.
            failed_in_batch = list(validated["failed"].keys())
            if failed_in_batch:
                if cancel_check():
                    # لغو قبل از شروع تلاش‌های تکی: نشانه‌های ناموفق این بچ
                    # که هنوز اعمال نشده‌اند را پاک کن؛ خطوط pending بمانند.
                    for segment_id in failed_in_batch:
                        failed_summary.pop(segment_id, None)
                    log("warning", "عملیات ترجمه توسط کاربر لغو شد.")
                    cancelled = True
                    break

                segment_by_id = {s["id"]: s for s in batch.segments}

                def retry_single(segment_id):
                    segment = segment_by_id[segment_id]
                    protected = protected_map.get(segment_id, segment["original"])
                    response = self.retry_manager.call_with_retries(
                        lambda: translate_fn([protected]),
                        cancel_check=cancel_check,
                    )
                    result = self.response_validator.validate_batch_response(
                        response, [segment], {segment_id: protected}
                    )
                    if segment_id in result["translations"]:
                        return result["translations"][segment_id]
                    raise RuntimeError(result["failed"].get(segment_id, "ترجمه ناموفق در تلاش مجدد."))

                recovered, still_failed = retry_failed_items(
                    {sid: failed_summary[sid] for sid in failed_in_batch},
                    retry_single,
                    max_rounds=self.max_item_retry_rounds,
                    cancel_check=cancel_check,
                )
                for segment_id, translated in recovered.items():
                    if on_result:
                        on_result(segment_id, translated, None)
                    succeeded += 1
                    done += 1  # بازیابی‌شده‌ها هم باید نوار درصد را جلو ببرند
                    failed_summary.pop(segment_id, None)
                if cancel_check():
                    # لغو در میانه تلاش‌های تکی: خطوط باقی‌مانده را ناموفق
                    # علامت نزن؛ نشانه‌های اعمال‌نشده را هم پاک کن تا در
                    # اجرای بعدی دوباره تلاش شوند.
                    for segment_id in still_failed:
                        failed_summary.pop(segment_id, None)
                    log("warning", "عملیات ترجمه توسط کاربر لغو شد.")
                    cancelled = True
                    break
                for segment_id, error in still_failed.items():
                    failed_summary[segment_id] = error
                    if on_result:
                        on_result(segment_id, None, error)
                done += len(still_failed)

            done = min(total, done)
            if on_progress:
                on_progress(done, total)
            if on_batch_done:
                on_batch_done(batch.index + 1, stats["total_batches"])
            processed_batches += 1

        cancelled = cancelled or bool(cancel_check())
        # Accounting guard: succeeded + failed must cover every segment. A
        # remainder means lines were silently skipped (a bug or a lost batch);
        # report them as «unprocessed» instead of pretending they never
        # existed — the UI can then say «N خط پردازش نشد» honestly.
        accounted = succeeded + len(failed_summary)
        unprocessed = max(0, total - accounted)
        if unprocessed and not cancelled:
            log(
                "error",
                f"{unprocessed} خط بدون نتیجه ماندند و در این اجرا پردازش نشدند.",
            )
        summary = {
            "total": total,
            "succeeded": succeeded,
            "failed": len(failed_summary),
            "unprocessed": unprocessed,
            "failed_segments": failed_summary,
            "cancelled": cancelled,
            "completed_batches": processed_batches,
            "total_batches": stats["total_batches"],
            "batch_size": stats["batch_size"],
        }
        if cancelled:
            log("warning", f"ترجمه لغو شد: {succeeded} خط ترجمه شد، {len(failed_summary)} خط ناموفق.")
        else:
            log(
                "info",
                f"ترجمه تمام شد: {succeeded} موفق، {len(failed_summary)} ناموفق از {total} خط.",
            )
        return summary
