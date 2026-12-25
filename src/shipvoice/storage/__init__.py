"""Storage: keep files by name in a bucket of your own.

    from shipvoice.storage.s3 import S3

    files = S3()                         # any S3-compatible bucket
    await files.put("calls/1.ogg", data)
    data = await files.get("calls/1.ogg")
    await files.delete("calls/1.ogg")

A bucket here is three calls, `put`, `get` and `delete`. `check` tells whether
the bucket and its keys work.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod

#: Where `Storage.check` writes its test file.
CHECK_PREFIX = "_shipvoice-check/"


class StorageError(Exception):
    """The bucket refused or could not be reached. `code` is its own word for
    why, such as NoSuchKey, or empty when it gave none."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


class Storage(ABC):
    @abstractmethod
    async def put(self, key: str, data: bytes) -> None:
        """Keep a file, in place of any with the same key."""

    @abstractmethod
    async def get(self, key: str) -> bytes:
        """A file's bytes. Raises StorageError when there is none."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Remove a file. One that is not there is no error."""

    async def check(self) -> None:
        """Raise StorageError unless a test file can be written, read back and
        removed: what a settings page asks when the keys are saved."""
        key = f"{CHECK_PREFIX}{uuid.uuid4()}"
        marker = b"shipvoice"
        await self.put(key, marker)
        try:
            if await self.get(key) != marker:
                raise StorageError(
                    "the bucket gave back something else than was written"
                )
        finally:
            await self.delete(key)


__all__ = ["CHECK_PREFIX", "Storage", "StorageError"]
