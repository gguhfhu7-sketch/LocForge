"""Batch creation and statistics.

Default batch size stays 40 (project requirement) and is configurable.
"""

from dataclasses import dataclass


@dataclass
class Batch:
    index: int
    segments: list

    def ids(self):
        return [s["id"] if isinstance(s, dict) else s.id for s in self.segments]

    def __len__(self):
        return len(self.segments)


class BatchManager:

    DEFAULT_BATCH_SIZE = 40

    def __init__(self, batch_size: int = DEFAULT_BATCH_SIZE):
        if not isinstance(batch_size, int) or batch_size < 1:
            raise ValueError("Batch size must be at least 1.")
        self.batch_size = batch_size

    def create_batches(self, segments):
        batches = []
        for start in range(0, len(segments), self.batch_size):
            batch = segments[start : start + self.batch_size]
            batches.append(Batch(index=len(batches), segments=batch))
        return batches

    def get_batch_statistics(self, batches):
        return {
            "total_batches": len(batches),
            "total_segments": sum(len(batch) for batch in batches),
            "batch_size": self.batch_size,
        }
