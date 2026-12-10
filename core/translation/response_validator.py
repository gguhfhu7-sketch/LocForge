"""Parses and validates model responses for a batch.

The model is expected to answer with numbered lines:

    [1] ترجمه اول
    [2] ترجمه دوم

Real models sometimes break the rules (merge lines, drop an index, add
commentary). This validator never throws; it returns a per-index result and
a list of problems so the retry layer can re-request only what failed.
"""

import re

_NUMBERED = re.compile(r"^\s*\[(\d+)\]\s?(.*)$", re.MULTILINE)
_CODE_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


class ResponseValidator:

    def parse_numbered_response(self, response_text: str, expected_count: int):
        """Parse a numbered response.

        Returns:
        {
            "items": {index (1-based int): text},
            "problems": [str],
            "complete": bool,
        }

        Multiline support (audit §7.1): models often wrap a long
        translation onto the following line even though the prompt asks for
        one line per item. Non-numbered lines are folded into the PREVIOUS
        item — but ONLY when the response is COMPLETE (every expected index
        present). When items are missing, a non-numbered line is much more
        likely to be commentary/garbage (the old behaviour discarded it and
        the per-item retry path handles the missing indices), so nothing is
        folded then. This both rescues wrapped translations and keeps the
        old «bad line must not poison a good item» guarantee.
        """
        problems = []
        items = {}

        if not response_text or not response_text.strip():
            return {
                "items": {},
                "problems": ["پاسخ مدل خالی بود."],
                "complete": False,
            }

        text = response_text.strip()
        # Models love wrapping answers in ``` fences; strip the outer one.
        text = _CODE_FENCE.sub("", text).strip()

        current = None
        continuations = {}  # index -> [extra lines] (not folded yet)
        for line in text.splitlines():
            numbered = _NUMBERED.match(line)
            if numbered:
                index = int(numbered.group(1))
                content = numbered.group(2)
                if index in items:
                    # Same index twice: keep the longer, non-empty version.
                    if len(content.strip()) > len(items[index]):
                        items[index] = content.strip()
                else:
                    items[index] = content.strip()
                current = index
            elif line.strip() and current is not None:
                continuations.setdefault(current, []).append(line.strip())
            # Lines before the first [n] item (commentary) are ignored.

        # Fold continuation lines only when the answer is complete — i.e.
        # every expected index was answered. An incomplete answer means the
        # model drifted (missing [n]); folding stray lines into good items
        # would then corrupt them (tests: one bad line must not kill a
        # batch).
        if expected_count and all(
            i in items for i in range(1, expected_count + 1)
        ):
            for index, extra_lines in continuations.items():
                if extra_lines:
                    items[index] = (items[index] + "\n" + "\n".join(extra_lines)).strip()

        if not items:
            problems.append(
                "پاسخ مدل شماره‌گذاری‌شده نبود؛ فرمت [شماره] متن رعایت نشده است."
            )
            return {"items": items, "problems": problems, "complete": False}

        for index in range(1, expected_count + 1):
            if index not in items:
                problems.append(f"شماره [{index}] در پاسخ پیدا نشد.")

        for index in items:
            if index < 1 or index > expected_count:
                problems.append(f"شماره نامعتبر [{index}] خارج از محدوده بچ.")
            elif not items[index]:
                problems.append(f"متن شماره [{index}] خالی است.")

        missing = [i for i in range(1, expected_count + 1) if i not in items]
        complete = not missing and not any(
            (items.get(i, "").strip() == "") for i in range(1, expected_count + 1)
        )

        return {"items": items, "problems": problems, "complete": complete}

    def validate_batch_response(self, response_text: str, batch_segments, protected_map):
        """Full validation: numbering + placeholder tokens per segment.

        *batch_segments*: list of segment dicts (must contain "id", "original").
        *protected_map*: {segment_id: protected_text} used for token checks.

        Returns:
        {
            "translations": {segment_id: restored_text},   # only valid ones
            "failed": {segment_id: error_message},
            "problems": [str],
        }
        """
        from core.translation.placeholder_protector import PlaceholderProtector

        protector = PlaceholderProtector()
        expected_count = len(batch_segments)

        parsed = self.parse_numbered_response(response_text, expected_count)
        translations = {}
        failed = {}

        for position, segment in enumerate(batch_segments, start=1):
            segment_id = segment["id"]
            protected_text = protected_map.get(segment_id, segment["original"])
            placeholders = segment.get("placeholders", [])

            text = parsed["items"].get(position)
            if text is None:
                failed[segment_id] = "پاسخی برای این خط دریافت نشد."
                continue

            token_check = protector.validate_protected(
                protected_text, text, placeholders
            )
            if not token_check["valid"]:
                failed[segment_id] = "؛ ".join(token_check["errors"])
                continue

            try:
                restored = protector.restore(text, placeholders)
            except ValueError as error:
                failed[segment_id] = str(error)
                continue

            # An EMPTY translation is never a success: the model was asked for
            # a numbered answer and gave nothing for this line. Counting it
            # as success here while the manager marks it failed made the two
            # ledgers disagree (summary said «موفق» but the file showed an
            # error) — the exact «خطا برای فایل سالم» bug.
            if not restored.strip():
                failed[segment_id] = "مدل برای این خط پاسخ خالی داد."
                continue

            # Multiset check against the ORIGINAL line (not the protected
            # one) — catches invented or garbled placeholders.
            restored_check = protector.validate_restored(
                segment.get("original", protected_text), restored
            )
            if not restored_check["valid"]:
                failed[segment_id] = "؛ ".join(restored_check["errors"])
                continue

            translations[segment_id] = restored

        return {
            "translations": translations,
            "failed": failed,
            "problems": parsed["problems"],
        }
