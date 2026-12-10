"""Unit tests: TXT parsing (خواندن فایل، کدگذاری، Newline، متادیتا)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.formats.txt_parser import TXTParser
from core.utils.exceptions import FileLoadError


@pytest.fixture
def parser():
    return TXTParser()


def _write(tmp_path, name, data: bytes):
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


def test_read_utf8_file(parser, tmp_path):
    path = _write(tmp_path, "game.txt", "Hello\nWorld\n".encode("utf-8"))
    result = parser.read_file(path)
    assert result["content"] == "Hello\nWorld\n"
    assert result["metadata"].line_count == 2
    assert result["metadata"].encoding == "utf-8"


def test_read_utf8_bom_preserved(parser, tmp_path):
    path = _write(tmp_path, "bom.txt", b"\xef\xbb\xbfHello\n")
    result = parser.read_file(path)
    assert result["metadata"].encoding == "utf-8-sig"
    assert result["content"] == "Hello\n"  # BOM stripped from content


def test_read_utf16_file(parser, tmp_path):
    path = _write(tmp_path, "u16.txt", "سلام\nWorld\n".encode("utf-16"))
    result = parser.read_file(path)
    assert result["content"] == "سلام\nWorld\n"
    assert result["metadata"].encoding == "utf-16"


def test_read_cp1256_persian(parser, tmp_path):
    # cp1256 defines Arabic letter forms (ي ك), not Farsi ی/ک
    text = "سلام و خوش آمدید به بازی".replace("ی", "ي").replace("ک", "ك")
    path = _write(tmp_path, "fa.txt", text.encode("cp1256"))
    result = parser.read_file(path)
    assert "آمديد" in result["content"]  # Arabic Yeh form preserved


def test_read_cp1252_ansi(parser, tmp_path):
    # raw cp1252 bytes: é, smart quotes
    path = _write(tmp_path, "ansi.txt", b"Caf\xe9 \x93quoted\x94\n")
    result = parser.read_file(path)
    assert "Caf" in result["content"]


def test_newline_detection_crlf(parser, tmp_path):
    path = _write(tmp_path, "crlf.txt", b"one\r\ntwo\r\n")
    result = parser.read_file(path)
    assert result["metadata"].newline == "CRLF"
    assert result["metadata"].has_final_newline is True


def test_newline_detection_mixed(parser, tmp_path):
    path = _write(tmp_path, "mixed.txt", b"one\r\ntwo\nthree\r\n")
    result = parser.read_file(path)
    assert result["metadata"].newline == "MIXED"
    # per-line endings are recorded for faithful reconstruction
    assert result["line_endings"] == ["CRLF", "LF", "CRLF"]


def test_no_final_newline(parser, tmp_path):
    path = _write(tmp_path, "nofinal.txt", b"one\ntwo")
    result = parser.read_file(path)
    assert result["metadata"].has_final_newline is False
    assert result["line_endings"][-1] == "NONE"


def test_empty_file(parser, tmp_path):
    path = _write(tmp_path, "empty.txt", b"")
    result = parser.read_file(path)
    assert result["metadata"].line_count == 0
    assert result["content"] == ""


def test_missing_file_raises(parser):
    with pytest.raises(FileLoadError):
        parser.read_file("no_such_file_anywhere.txt")


def test_unsupported_extension(parser, tmp_path):
    path = _write(tmp_path, "game.dat", b"data")
    with pytest.raises(FileLoadError):
        parser.read_file(path)


def test_directory_raises(parser, tmp_path):
    with pytest.raises(FileLoadError):
        parser.read_file(str(tmp_path))


def test_manual_encoding_override(parser, tmp_path):
    # A UTF-8 Persian file, but read with explicit cp1256 (mojibake, no crash)
    path = _write(tmp_path, "manual.txt", "سلام\n".encode("utf-8"))
    result = parser.read_file(path, encoding="cp1256")
    assert result["metadata"].encoding == "cp1256"


def test_invalid_manual_encoding_raises(parser, tmp_path):
    path = _write(tmp_path, "bad.txt", b"\xff\xfe\x00")  # invalid UTF-8
    with pytest.raises(FileLoadError):
        parser.read_file(path, encoding="utf-8")
