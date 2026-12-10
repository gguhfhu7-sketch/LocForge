"""Line-based text analysis.

Turns the raw content of a file into translatable ``TextEntry`` entries:

- Empty/whitespace-only lines are NOT translatable but stay in the file and
  are reproduced untouched by the writer.
- Every entry keeps its 1-based line number and its exact line ending.
- Leading (indent) and trailing whitespace are captured and stripped before
  translation; the writer restores them so game-script indentation survives.
- Placeholders are detected per line (they get protected later, per entry).
- Duplicate source lines are flagged (``is_duplicate`` / ``duplicate_of``)
  so the UI can offer to reuse an existing translation.
- Lines that consist only of placeholders/symbols (e.g. "----------") are
  marked non-translatable: translating them is pointless and risky.
"""

import re

from core.formats.protection.placeholder_detector import PlaceholderDetector
from core.formats.text_entry import TextEntry
from core.utils.exceptions import AnalysisError

# A "line" made only of symbols/punctuation is not worth translating.
_SYMBOL_ONLY = re.compile(r"^[\s\W_]+$", re.UNICODE)
# But a line containing at least one letter/digit (any script) is text.
_HAS_WORD = re.compile(r"[^\W_]", re.UNICODE)


class TextAnalyzer:

    def __init__(self, placeholder_detector: PlaceholderDetector = None):
        self.placeholder_detector = placeholder_detector or PlaceholderDetector()

    def analyze(self, content: str, line_endings=None):
        """Return {"total_lines", "translatable_count", "entries", "segments"}.

        ``segments`` is the plain-dict view kept for API compatibility with
        the first version of the project.
        """
        if content is None:
            raise AnalysisError("متنی برای تحلیل وجود ندارد.", "No content to analyze.")

        if line_endings is None:
            # Infer per-line endings when the caller has none (unit tests,
            # project files loaded without parser info).
            line_endings = []
            for line in content.splitlines(keepends=True):
                if line.endswith("\r\n"):
                    line_endings.append("CRLF")
                elif line.endswith("\n"):
                    line_endings.append("LF")
                elif line.endswith("\r"):
                    line_endings.append("CR")
                else:
                    line_endings.append("NONE")

        lines = content.splitlines(keepends=True)
        if len(line_endings) < len(lines):
            # LF-BUG-008: pad with the REAL shortfall (len(lines) -
            # len(line_endings)); the old expression subtracted len(lines)
            # from itself (always zero) and the loop then indexed past the
            # end of the endings list.
            line_endings = list(line_endings) + ["NONE"] * (len(lines) - len(line_endings))

        entries = []
        first_seen = {}
        empty_lines = 0

        for index, line in enumerate(lines):
            line_number = index + 1
            ending = line_endings[index]

            # Remove the exact ending to get the visible text.
            if ending == "CRLF":
                text = line[:-2]
            elif ending in ("LF", "CR"):
                text = line[:-1]
            else:
                text = line

            if not text.strip():
                empty_lines += 1
                continue  # empty line — preserved, not translatable

            indent_match = re.match(r"^[ \t\f\v]*", text)
            indent = indent_match.group(0) if indent_match else ""
            trailing = text[len(text.rstrip()) :] if text.strip() else ""
            core = text[len(indent) : len(text) - len(trailing)] if text.strip() else ""

            if not core:
                # whitespace-only line — keep as non-translatable
                continue

            translatable = bool(_HAS_WORD.search(core)) and not _SYMBOL_ONLY.match(core)

            if not translatable:
                continue

            placeholders = self.placeholder_detector.detect(core)

            key = core
            is_duplicate = key in first_seen
            duplicate_of = first_seen.get(key, 0)

            entry = TextEntry(
                id=len(entries) + 1,
                line_number=line_number,
                original=core,
                indent=indent,
                trailing=trailing,
                newline=ending,
                placeholders=placeholders,
                status="pending",
                is_duplicate=is_duplicate,
                duplicate_of=duplicate_of,
                chars=len(core),
            )
            entries.append(entry)

            if not is_duplicate:
                first_seen[key] = line_number

        segments = [entry.to_dict() for entry in entries]

        return {
            "total_lines": len(lines),
            "translatable_count": len(entries),
            "empty_lines": empty_lines,
            "entries": entries,
            "segments": segments,
        }
