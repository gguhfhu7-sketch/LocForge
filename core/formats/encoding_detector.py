"""Encoding detection and safe encode/decode helpers.

Bug fixed vs. the original version:
- The old detector only understood BOMs and UTF-8 and returned ``None`` for
  every other file, so ANSI/Windows codepage game files failed to load.
- Now a cascade of common codepages (cp1256 Persian/Arabic, cp1252, ...)
  is tried and ``latin-1`` is the final guaranteed fallback.

BOM handling is centralised here: ``decode_bytes``/``encode_text`` round-trip
BOM-prefixed files (utf-8-sig, utf-16, utf-16-be, utf-32) so that exported
files keep the exact byte signature of the original.
"""

import codecs
import logging

logger = logging.getLogger("locforge.encoding")

# BOM signatures, longest first so utf-32 is checked before utf-16.
# LE variants map to the stdlib names that handle BOM themselves (utf-16,
# utf-32); BE variants keep manual BOM handling.
_BOM_SIGNATURES = [
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
    (codecs.BOM_UTF16_LE, "utf-16"),
]

# Codepages commonly used by (older) PC games. All are single-byte tables
# that decode almost anything, so detection uses scoring (see below):
# the codepage whose decode "looks most like real text" wins.
_CODEPAGE_CASCADE = [
    "cp1252",   # Western ANSI (most common in games)
    "cp1256",   # Persian/Arabic Windows
    "cp1255",   # Hebrew Windows
    "cp1250",   # Central European
    "cp1251",   # Cyrillic
    "cp1254",   # Turkish
    "cp932",    # Shift-JIS
    "cp936",    # GBK
    "cp949",    # CP949
    "cp950",    # Big5
    "latin-1",  # never fails — guaranteed last resort
]


def _score_text(text: str) -> float:
    """Heuristic quality score for a decoded text (higher = more plausible).

    Real text is mostly ASCII + letters of the language the codepage targets.
    Wrong codepages produce control chars or floating combining marks.
    All letter scripts (Latin, Cyrillic, Arabic, Hebrew, CJK) weigh the same;
    a second pass (see _detect_codepage) resolves same-score ties by looking
    for *coherent* non-Latin script evidence.
    """
    if not text:
        return 0.0
    score = 0.0
    for char in text:
        code = ord(char)
        if code in (0x09, 0x0A, 0x0D) or 0x20 <= code < 0x7F:
            score += 1.0                                    # ASCII core
        elif 0x0600 <= code <= 0x06FF:                      # Arabic/Persian
            # floating combining marks are noise
            score += 0.0 if (0x0610 <= code <= 0x061A or 0x064B <= code <= 0x065F or code == 0x0670) else 3.15
        elif 0xFB50 <= code <= 0xFDFF or 0xFE70 <= code <= 0xFEFF:
            score += 3.15                                   # Arabic presentation forms
        elif 0x0590 <= code <= 0x05FF:
            score += 3.15                                   # Hebrew
        elif 0x0400 <= code <= 0x04FF:
            score += 3.15                                   # Cyrillic
        elif 0x4E00 <= code <= 0x9FFF or 0x3040 <= code <= 0x30FF or 0xAC00 <= code <= 0xD7AF:
            score += 3.15                                   # CJK / Kana / Hangul
        elif 0x0100 <= code <= 0x017F:
            score += 3.15                                   # Latin Extended-A
        elif 0x00C0 <= code <= 0x00FF or code in (0x2018, 0x2019, 0x201C, 0x201D, 0x2013, 0x2014, 0x2026):
            score += 3.15                                   # Latin-1 letters + smart punctuation
        elif 0x80 <= code <= 0x9F:
            score -= 3.0                                    # C1 controls = wrong codepage
        else:
            score += 0.2
    return score / len(text)


def _script_evidence(text: str) -> int:
    """Count of coherent non-Latin script characters (detect-pass evidence)."""
    count = 0
    for char in text:
        code = ord(char)
        if 0x0600 <= code <= 0x06FF and not (
            0x0610 <= code <= 0x061A or 0x064B <= code <= 0x065F or code == 0x0670
        ):
            count += 1                                      # Arabic/Persian
        elif 0xFB50 <= code <= 0xFDFF or 0xFE70 <= code <= 0xFEFF:
            count += 1
        elif 0x0590 <= code <= 0x05FF:
            count += 1                                      # Hebrew
        elif 0x0400 <= code <= 0x04FF:
            count += 1                                      # Cyrillic
        elif 0x3040 <= code <= 0x30FF:
            count += 6                                      # Kana → definitely Japanese
        elif 0xAC00 <= code <= 0xD7AF:
            count += 3                                      # Hangul (EUC-KR pairs overlap GBK/SJIS)
        elif 0x4E00 <= code <= 0x9FFF:
            count += 3                                      # CJK ideograph: 2-byte char
    return count


def _detect_codepage(candidates, data: bytes) -> str:
    """Score every candidate; return the most plausible decode.

    All single-byte codepages decode almost anything, so raw guesses are
    cross-checked with a text-plausibility score (e.g. a cp1255 decode of a
    Persian file yields Hebrew noise). Ties are resolved by script evidence:
    a decode containing a coherent block of non-Latin characters (>= 6) wins
    over an equally-scored Latin interpretation. A couple of stray accented
    characters are NOT evidence, so Western files stay on cp1252.
    """
    results = []
    for encoding in candidates:
        try:
            text = data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        results.append((encoding, _score_text(text), _script_evidence(text)))
        # pure-ASCII decode short-circuits: no other candidate can beat it
        if results[-1][1] >= 0.999 and not any(ord(c) > 0x7E for c in text):
            return encoding

    if not results:
        return "latin-1"

    best_score = max(r[1] for r in results)
    near_best = [r for r in results if r[1] >= best_score - 0.01]
    evidenced = [r for r in near_best if r[2] >= 6]
    if evidenced:
        return max(evidenced, key=lambda r: r[2])[0]
    return near_best[0][0]

# Encodings for which the stdlib codec strips/prepends the BOM itself.
_BOM_STDLIB_CODECS = {"utf-8-sig", "utf-16"}


def detect_encoding(data: bytes):
    """Return the best-guess encoding name for *data*, never ``None``."""
    if not data:
        return "utf-8"

    for signature, encoding in _BOM_SIGNATURES:
        if data.startswith(signature):
            return encoding

    # UTF-8 first: strict decode, the safest and most common today.
    try:
        data.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass

    # Score-based codepage detection (all single-byte codepages decode
    # almost anything, so "first that works" would always pick the first).
    return _detect_codepage(list(_CODEPAGE_CASCADE), data)


def decode_bytes(data: bytes, encoding: str = None):
    """Decode *data* and return ``(content, encoding)``.

    BOM bytes are removed from the returned content. ``encoding`` may be
    given to force a specific codec (manual override from the UI).
    """
    if encoding:
        encoding = encoding.strip()
        if encoding not in _BOM_STDLIB_CODECS:
            # Strip a leading BOM manually for codecs that keep it as U+FEFF.
            for signature, bom_encoding in _BOM_SIGNATURES:
                if data.startswith(signature) and bom_encoding == encoding:
                    data = data[len(signature):]
                    break
        try:
            content = data.decode(encoding)
            return content, encoding
        except (UnicodeDecodeError, LookupError) as error:
            raise ValueError(
                f"Cannot decode file with encoding '{encoding}': {error}"
            ) from error

    detected = detect_encoding(data)
    if detected in _BOM_STDLIB_CODECS:
        content = data.decode(detected)  # stdlib strips the BOM
        return content, detected

    for signature, bom_encoding in _BOM_SIGNATURES:
        if data.startswith(signature) and bom_encoding == detected:
            content = data[len(signature):].decode(detected)
            return content, detected

    return data.decode(detected), detected


def encode_text(content: str, encoding: str) -> bytes:
    """Encode *content* back to bytes, restoring the BOM when required.

    Round-trips with :func:`decode_bytes`: ``encode_text(decode_bytes(b)[0],
    enc)`` reproduces the original byte stream.
    """
    if encoding in _BOM_STDLIB_CODECS:
        # stdlib codecs add the BOM themselves (utf-8-sig, utf-16 → LE BOM).
        return content.encode(encoding)

    for signature, bom_encoding in _BOM_SIGNATURES:
        if bom_encoding == encoding:
            return signature + content.encode(encoding)

    return content.encode(encoding)


def can_encode(content: str, encoding: str):
    """Return a list of sample characters that cannot be encoded (may be empty)."""
    bad = []
    for char in content:
        try:
            char.encode(encoding)
        except UnicodeEncodeError:
            bad.append(char)
        except LookupError:
            return [char]
    return bad


def list_supported_encodings():
    """Encodings offered in the manual-override dropdown of the UI."""
    return [
        {"value": "auto", "label": "تشخیص خودکار (Auto)"},
        {"value": "utf-8", "label": "UTF-8"},
        {"value": "utf-8-sig", "label": "UTF-8 با BOM"},
        {"value": "utf-16", "label": "UTF-16 (BOM)"},
        {"value": "utf-16-le", "label": "UTF-16 LE"},
        {"value": "utf-16-be", "label": "UTF-16 BE"},
        {"value": "utf-32", "label": "UTF-32 (BOM)"},
        {"value": "cp1256", "label": "Windows-1256 (عربی/فارسی)"},
        {"value": "cp1252", "label": "Windows-1252 (ANSI)"},
        {"value": "cp1250", "label": "Windows-1250"},
        {"value": "cp1251", "label": "Windows-1251 (سیریلیک)"},
        {"value": "cp1254", "label": "Windows-1254 (ترکی)"},
        {"value": "cp932", "label": "Shift-JIS (ژاپنی)"},
        {"value": "cp936", "label": "GBK (چینی ساده)"},
        {"value": "cp949", "label": "CP949 (کره‌ای)"},
        {"value": "cp950", "label": "Big5 (چینی سنتی)"},
        {"value": "latin-1", "label": "Latin-1 / ISO-8859-1"},
    ]


# Backwards-compatible facade -------------------------------------------------
class EncodingDetector:
    """Static facade kept for compatibility with earlier project code."""

    @staticmethod
    def detect(data: bytes):
        return detect_encoding(data)

    @staticmethod
    def decode(data: bytes, encoding: str = None):
        return decode_bytes(data, encoding)

    @staticmethod
    def encode(content: str, encoding: str) -> bytes:
        return encode_text(content, encoding)
