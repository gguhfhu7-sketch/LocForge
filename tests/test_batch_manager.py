"""Unit tests: batch management (مدیریت Batch — پیش‌فرض ۴۰، قابل تنظیم)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.batch.batch_manager import BatchManager
from core.translation.batch_manager import BatchManager as LegacyBatchManager


def test_default_batch_size_is_40():
    manager = BatchManager()
    assert manager.batch_size == 40
    assert LegacyBatchManager().batch_size == 40  # compatibility shim


def test_custom_batch_size():
    manager = BatchManager(batch_size=10)
    assert manager.batch_size == 10


def test_invalid_batch_size_rejected():
    with pytest.raises(ValueError):
        BatchManager(batch_size=0)
    with pytest.raises(ValueError):
        BatchManager(batch_size=-5)


def test_create_batches_exact_split():
    manager = BatchManager(batch_size=3)
    segments = [{"id": i} for i in range(1, 10)]  # 9 segments
    batches = manager.create_batches(segments)
    assert len(batches) == 3
    assert [len(b) for b in batches] == [3, 3, 3]
    assert batches[0].ids() == [1, 2, 3]
    assert batches[2].ids() == [7, 8, 9]


def test_create_batches_with_remainder():
    manager = BatchManager(batch_size=4)
    segments = [{"id": i} for i in range(1, 11)]  # 10 segments
    batches = manager.create_batches(segments)
    assert len(batches) == 3
    assert [len(b) for b in batches] == [4, 4, 2]


def test_create_batches_empty():
    batches = BatchManager(40).create_batches([])
    assert batches == []


def test_single_batch_when_smaller_than_size():
    manager = BatchManager(batch_size=100)
    segments = [{"id": 1}, {"id": 2}]
    batches = manager.create_batches(segments)
    assert len(batches) == 1


def test_batch_statistics():
    manager = BatchManager(batch_size=40)
    segments = [{"id": i} for i in range(1, 101)]  # 100 segments
    batches = manager.create_batches(segments)
    stats = manager.get_batch_statistics(batches)
    assert stats["total_batches"] == 3
    assert stats["total_segments"] == 100
    assert stats["batch_size"] == 40
