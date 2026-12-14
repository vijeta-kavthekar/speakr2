"""S3-compatible storage, such as Cloudflare R2, with keys from environment variables only.

``SPEAKR2_S3_ENDPOINT``, ``SPEAKR2_S3_KEY_ID`` and ``SPEAKR2_S3_SECRET`` are read from the
environment, or from a git-ignored ``.env`` file. They are never read from a config, and
every message this module produces has them removed, in case storage echoes one back.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from speakr2.storage import Storage, StorageError, Stored

__all__ = ["ENV_ENDPOINT", "ENV_KEY_ID", "ENV_SECRET", "S3Storage", "load_env_file", "redact"]

ENV_ENDPOINT = "SPEAKR2_S3_ENDPOINT"
ENV_KEY_ID = "SPEAKR2_S3_KEY_ID"
ENV_SECRET = "SPEAKR2_S3_SECRET"
_ENV_NAMES = (ENV_ENDPOINT, ENV_KEY_ID, ENV_SECRET)


def load_env_file(*folders: Path) -> list[Path]:
    """Read ``SPEAKR2_*`` settings from ``.env`` files, without replacing ones already set.

    The first folder wins when two files set the same name. Other names are ignored, so a
    project's ``.env`` can hold settings for other tools.
    """
    read: list[Path] = []
    for folder in folders:
        path = folder / ".env"
        if not path.is_file() or path in read:
            continue
        read.append(path)
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.removeprefix("export ").partition("=")
            name, value = name.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            if name.startswith("SPEAKR2_") and value and name not in os.environ:
                os.environ[name] = value
    return read


def redact(text: str, env: Mapping[str, str] | None = None) -> str:
    """``text`` with any storage setting's value replaced by its name."""
    env = os.environ if env is None else env
    for name in _ENV_NAMES:
        value = env.get(name, "")
        if len(value) >= 4:
            text = text.replace(value, f"<{name}>")
            text = text.replace(value.removeprefix("https://"), f"<{name}>")
    return text


class S3Storage(Storage):
    def __init__(self, bucket: str, env: Mapping[str, str] | None = None) -> None:
        env = os.environ if env is None else env
        missing = [name for name in _ENV_NAMES if not env.get(name)]
        if missing:
            raise StorageError(
                f"set {', '.join(missing)} as environment variables or in a .env file "
                "next to the config; keys are never read from the config"
            )
        import boto3
        from botocore.config import Config as BotoConfig

        self.bucket = bucket
        self._env = {name: env[name] for name in _ENV_NAMES}
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=env[ENV_ENDPOINT],
            aws_access_key_id=env[ENV_KEY_ID],
            aws_secret_access_key=env[ENV_SECRET],
            # R2 ignores the region but boto3 needs one; "auto" is what R2 documents.
            region_name="auto",
            config=BotoConfig(retries={"max_attempts": 5, "mode": "standard"}),
        )

    def _error(self, action: str, exc: Exception) -> StorageError:
        return StorageError(redact(f"{action}: {exc}", self._env))

    def list(self, prefix: str) -> dict[str, Stored]:
        from botocore.exceptions import BotoCoreError, ClientError

        found: dict[str, Stored] = {}
        try:
            pages = self._client.get_paginator("list_objects_v2").paginate(
                Bucket=self.bucket, Prefix=prefix
            )
            for page in pages:
                for item in page.get("Contents", []):
                    found[item["Key"]] = Stored(item["ETag"].strip('"'), int(item["Size"]))
        except (BotoCoreError, ClientError) as exc:
            raise self._error(f"could not list bucket {self.bucket}", exc) from None
        return found

    def put(
        self, key: str, path: Path, content_type: str, cache_control: str, fingerprint: str
    ) -> None:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            with path.open("rb") as body:
                self._client.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=body,
                    ContentType=content_type,
                    CacheControl=cache_control,
                    Metadata={"speakr2-fingerprint": fingerprint},
                )
        except (BotoCoreError, ClientError) as exc:
            raise self._error(f"could not upload {key}", exc) from None
