"""S3-kompatibilis objektumtar. Helyben SeaweedFS, a tesztekben moto.

A boto3 szinkron kliens, ezert minden hivas `anyio.to_thread`-en fut: igy az
esemenyciklus nem akad meg. A kulcsszerkezet szandekosan determinisztikus,
hogy a mentes es a visszaallitas ellenorizheto legyen:

    notes/{note_id}/original/{filename}
    notes/{note_id}/preview/preview.png
    materials/{material_id}/{filename}
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import anyio
import boto3
from botocore.client import Config as BotoConfig
from botocore.exceptions import ClientError

from app.config import Settings, get_settings
from app.observability import get_logger

log = get_logger(__name__)


class StorageError(RuntimeError):
    """Objektumtar-muvelet nem sikerult."""


@dataclass(frozen=True, slots=True)
class StoredObject:
    key: str
    size: int
    content_type: str


def object_key(prefix: str, identifier: Any, filename: str) -> str:
    """Biztonsagos kulcs eloallitasa: a felhasznaloi fajlnev nem torhet ki."""
    safe = quote(filename.replace("/", "_").replace("\\", "_"), safe="._-")
    return f"{prefix}/{identifier}/{safe}"


class ObjectStorage:
    """Vekony reteg az S3 API fole, hogy a kod tesztelheto es cserelheto legyen."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._client = boto3.client(
            "s3",
            endpoint_url=self._settings.s3_endpoint_url,
            region_name=self._settings.s3_region,
            aws_access_key_id=self._settings.s3_access_key.get_secret_value(),
            aws_secret_access_key=self._settings.s3_secret_key.get_secret_value(),
            # A path-style cimzes a sajat uzemeltetett tarhoz kell; felhoben is mukodik.
            config=BotoConfig(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                retries={"max_attempts": 3, "mode": "standard"},
                connect_timeout=3,
                read_timeout=10,
            ),
        )

    @property
    def bucket(self) -> str:
        return self._settings.s3_bucket

    # -- blokkolo muveletek szalban ---------------------------------------- #
    async def ensure_bucket(self) -> None:
        """Idempotens: ha a bucket mar letezik, nem hiba."""
        await anyio.to_thread.run_sync(self._ensure_bucket_sync)

    def _ensure_bucket_sync(self) -> None:
        try:
            self._client.head_bucket(Bucket=self.bucket)
            return
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code not in {"404", "NoSuchBucket", "403"}:
                raise StorageError(f"bucket ellenorzes sikertelen: {code}") from exc
        try:
            self._client.create_bucket(Bucket=self.bucket)
            log.info("objektumtar_bucket_letrehozva", bucket=self.bucket)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code not in {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}:
                raise StorageError(f"bucket letrehozas sikertelen: {code}") from exc

    async def put(self, key: str, data: bytes, content_type: str) -> StoredObject:
        await anyio.to_thread.run_sync(self._put_sync, key, data, content_type)
        return StoredObject(key=key, size=len(data), content_type=content_type)

    def _put_sync(self, key: str, data: bytes, content_type: str) -> None:
        try:
            self._client.put_object(
                Bucket=self.bucket, Key=key, Body=data, ContentType=content_type
            )
        except ClientError as exc:
            raise StorageError(f"feltoltes sikertelen: {key}") from exc

    async def get(self, key: str) -> bytes:
        return await anyio.to_thread.run_sync(self._get_sync, key)

    def _get_sync(self, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self.bucket, Key=key)
            body: bytes = response["Body"].read()
            return body
        except ClientError as exc:
            raise StorageError(f"letoltes sikertelen: {key}") from exc

    async def delete_prefix(self, prefix: str) -> int:
        """Egy rekord minden objektumanak torlese (pl. jegyzet torlesekor)."""
        return await anyio.to_thread.run_sync(self._delete_prefix_sync, prefix)

    def _delete_prefix_sync(self, prefix: str) -> int:
        paginator = self._client.get_paginator("list_objects_v2")
        removed = 0
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
            if keys:
                self._client.delete_objects(Bucket=self.bucket, Delete={"Objects": keys})
                removed += len(keys)
        return removed

    async def presigned_url(self, key: str, *, expires_in: int = 300) -> str:
        """Idoben korlatozott letoltesi hivatkozas.

        A nagy fajlokat sosem proxyzzuk az alkalmazason keresztul: a letoltesi
        vegpont erre a hivatkozasra ad atiranyitast. Igy az API-pod nem valik
        savszelesseg-szuk keresztmetszette, es a memoriahasznalat allando.
        """
        return await anyio.to_thread.run_sync(self._presign_sync, key, expires_in)

    def _presign_sync(self, key: str, expires_in: int) -> str:
        try:
            url: str = self._client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=expires_in,
            )
            return url
        except ClientError as exc:
            raise StorageError(f"hivatkozas eloallitasa sikertelen: {key}") from exc

    async def healthy(self) -> bool:
        """Keszenlegi ellenorzes: elerheto-e a bucket."""
        try:
            await anyio.to_thread.run_sync(self._head_bucket_sync)
        except Exception:
            return False
        return True

    def _head_bucket_sync(self) -> None:
        self._client.head_bucket(Bucket=self.bucket)


_storage: ObjectStorage | None = None


def get_storage(settings: Settings | None = None) -> ObjectStorage:
    global _storage
    if _storage is None:
        _storage = ObjectStorage(settings)
    return _storage


def reset_storage() -> None:
    """Tesztekhez: a kliens ujrainicializalasa."""
    global _storage
    _storage = None
