"""Backwards-compatible shim.

The canonical BatchManager lives in ``core.batch.batch_manager`` (it is used
by the BatchProcessor). This module keeps the old import path working
without maintaining two conflicting implementations.
"""

from core.batch.batch_manager import Batch, BatchManager

__all__ = ["Batch", "BatchManager"]
