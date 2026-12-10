"""Unit tests: encoding detection + BOM round-trip (تشخیص Encoding)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.formats.encoding_detector import (
    can_encode,
    decode_bytes,
    detect_encoding,
    encode_text,
)


def test_detect_utf8():
    assert detect_encoding("Hello\n".encode("utf-8")) == "utf-8"


def test_detect_utf8_bom():
    assert detect_encoding(b"\xef\xbb\xbfHello") == "utf-8-sig"


def test_detect_utf16_le_bom():
    assert detect_encoding("سلام".encode("utf-16")) == "utf-16"


def test_detect_utf16_be_bom():
    assert detect_encoding(b"\xfe\xff\x00H\x00i") == "utf-16-be"


def test_detect_cp1256_persian():
    # NOTE: cp1256 has no Farsi Yeh (ی U+06CC) — real ANSI Persian files use
    # the Arabic forms (ي ك) that the codepage actually defines.
    data = "سلام و خوش آمدید به بازی".replace("ی", "ي").replace("ک", "ك").encode("cp1256")
    assert detect_encoding(data) == "cp1256"


def test_detect_cp1252():
    data = "Caf\xe9".encode("cp1252")
    detected = detect_encoding(data)
    # cp1250/cp1252 share most positions — either is an acceptable guess and
    # the UI offers a manual override; it must simply be a working codepage.
    assert detected in ("cp1252", "cp1250", "latin-1", "cp1254")


def test_detect_never_returns_none():
    # any byte sequence must resolve to SOME encoding
    assert detect_encoding(bytes(range(0, 256))) is not None


def test_decode_encode_roundtrip_utf8_bom():
    original = "Hello → سلام\n".encode("utf-8-sig")
    content, encoding = decode_bytes(original)
    assert encoding == "utf-8-sig"
    rebuilt = encode_text(content, encoding)
    assert rebuilt == original


def test_decode_encode_roundtrip_utf16():
    original = "Game Text — متن بازی\n".encode("utf-16")
    content, encoding = decode_bytes(original)
    assert encode_text(content, encoding) == original


def test_decode_encode_roundtrip_cp1256():
    original = "سلام و خوش آمدید".replace("ی", "ي").replace("ک", "ك").encode("cp1256")
    content, encoding = decode_bytes(original)
    assert encoding == "cp1256"
    assert encode_text(content, encoding) == original


def test_decode_with_explicit_encoding():
    content, encoding = decode_bytes("سلام".encode("utf-8"), "utf-8")
    assert content == "سلام"
    assert encoding == "utf-8"


def test_decode_invalid_explicit_encoding_raises():
    with pytest.raises(ValueError):
        decode_bytes(b"\xff\xfe\xfa", "utf-8")


def test_can_encode_reports_unencodable():
    bad = can_encode("سلام", "cp1252")
    assert len(bad) > 0
    assert can_encode("hello", "cp1252") == []
