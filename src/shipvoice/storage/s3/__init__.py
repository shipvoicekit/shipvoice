"""S3 as Storage: AWS S3, Cloudflare R2, a Railway bucket, or any store that
speaks S3's API, such as MinIO, SeaweedFS, Backblaze B2 or Wasabi.

    from shipvoice.storage.s3 import S3

    files = S3()             # SHIPVOICE_S3_BUCKET, SHIPVOICE_S3_ACCESS_KEY,
                             # SHIPVOICE_S3_SECRET_KEY, SHIPVOICE_S3_ENDPOINT
    files = S3("my-files", key="...", secret="...", region="eu-west-1")

Leave the endpoint out for AWS. boto3 is synchronous, so each call runs in a
thread.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any, Literal

from shipvoice.sdk.extras import require
from shipvoice.storage import Storage, StorageError

#: 'path' puts the bucket's name in the address's path, 'virtual' in its host,
#: and 'auto' leaves the choice to boto3.
Addressing = Literal["auto", "path", "virtual"]


class S3(Storage):
    def __init__(
        self,
        bucket: str | None = None,
        *,
        key: str | None = None,
        secret: str | None = None,
        endpoint: str | None = None,
        region: str | None = None,
        addressing: Addressing = "auto",
        make: bool = False,
    ) -> None:
        """`make` creates the bucket when the first file finds none, for a store
        that starts empty."""
        env = os.environ.get
        self.bucket = bucket or env("SHIPVOICE_S3_BUCKET", "")
        self.endpoint = endpoint or env("SHIPVOICE_S3_ENDPOINT") or None
        self.region = region or env("SHIPVOICE_S3_REGION") or "us-east-1"
        self._key = key or env("SHIPVOICE_S3_ACCESS_KEY", "")
        self._secret = secret or env("SHIPVOICE_S3_SECRET_KEY", "")
        for value, name, field in (
            (self.bucket, "its bucket's name", "BUCKET"),
            (self._key, "an access key", "ACCESS_KEY"),
            (self._secret, "a secret key", "SECRET_KEY"),
        ):
            if not value:
                raise ValueError(
                    f"S3 needs {name}: pass it, or set SHIPVOICE_S3_{field}."
                )
        self._addressing = addressing
        self._make = make
        self._made: Any = None

    @property
    def _client(self) -> Any:
        """One client per bucket, made on first use."""
        if self._made is None:
            require("s3", "S3", "boto3")
            import boto3
            from botocore.config import Config

            self._made = boto3.client(
                "s3",
                endpoint_url=self.endpoint,
                aws_access_key_id=self._key,
                aws_secret_access_key=self._secret,
                region_name=self.region,
                config=Config(
                    connect_timeout=5,
                    read_timeout=30,
                    retries={"max_attempts": 2},
                    s3={"addressing_style": self._addressing},
                ),
            )
        return self._made

    def _ask(self, method: str, fields: dict[str, Any]) -> Any:
        client = self._client
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            answer = getattr(client, method)(Bucket=self.bucket, **fields)
            return answer["Body"].read() if method == "get_object" else None
        except ClientError as error:
            code = str(error.response.get("Error", {}).get("Code", "refused"))
            raise StorageError(f"the bucket answered {code}", code) from error
        except BotoCoreError as error:
            raise StorageError(f"the bucket could not be reached: {error}") from error

    async def _call(self, method: str, **fields: Any) -> Any:
        return await asyncio.to_thread(self._ask, method, fields)

    async def put(self, key: str, data: bytes) -> None:
        try:
            await self._call("put_object", Key=key, Body=data)
        except StorageError as error:
            if not self._make or error.code != "NoSuchBucket":
                raise
            await self._call("create_bucket")
            await self._call("put_object", Key=key, Body=data)

    async def get(self, key: str) -> bytes:
        return bytes(await self._call("get_object", Key=key))

    async def delete(self, key: str) -> None:
        await self._call("delete_object", Key=key)


__all__ = ["S3", "Addressing"]
