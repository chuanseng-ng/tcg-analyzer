"""Read-through local cache and integrity verifier for registered model bundles.

Bridges spec §58's ``model_bundles`` registry with ``ObjectStorage`` so workers
can fetch immutable model weights at runtime without shipping weights in git or
container images.

Cache files live under a writable directory (defaulting to ``/tmp/tcg-models``
so ``read_only: true`` worker containers need no extra volume) and are written
atomically via temp file + :func:`os.replace`. When ``training_config`` records
an ``artifact_sha256`` hex digest, both cache hits and fresh downloads are
verified against it before a path is ever returned.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncConnection
from tcg_domain import VERSION_PATTERN
from tcg_shared.storage import ObjectStorage, StorageKey

from tcg_api.models.tables import ModelStatus, model_bundles

__all__ = [
    "ModelArtifactError",
    "ModelArtifactIntegrityError",
    "ModelArtifactStore",
    "ModelBundleRecord",
]

_SHA256_HEX_LEN: Final = 64


class ModelArtifactError(ValueError):
    """A model bundle reference cannot be resolved safely."""


class ModelArtifactIntegrityError(ModelArtifactError):
    """Downloaded or cached artifact bytes do not match their recorded SHA-256."""


@dataclass(frozen=True, slots=True)
class ModelBundleRecord:
    """The immutable metadata a worker needs to fetch one registered bundle."""

    model_name: str
    model_version: str
    training_dataset_version: str
    artifact_location: str
    status: ModelStatus
    sha256: str | None = None

    def __post_init__(self) -> None:
        if "latest" in self.model_version or not VERSION_PATTERN.match(self.model_version):
            raise ModelArtifactError(
                f"model_version must be an explicit immutable version, got {self.model_version!r}"
            )
        if not self.artifact_location.strip():
            raise ModelArtifactError("artifact_location must not be blank")
        if "latest" in self.artifact_location:
            raise ModelArtifactError(
                f"artifact_location must not use a moving pointer: {self.artifact_location!r}"
            )
        parts = PurePosixPath(self.artifact_location).parts
        if self.artifact_location.startswith("/") or ".." in parts:
            raise ModelArtifactError(
                f"artifact_location must be a relative object key without traversal: "
                f"{self.artifact_location!r}"
            )
        if self.sha256 is not None:
            normalized = self.sha256.lower()
            if len(normalized) != _SHA256_HEX_LEN or any(
                c not in "0123456789abcdef" for c in normalized
            ):
                raise ModelArtifactError(
                    f"sha256 must be a 64-character hex digest, got {self.sha256!r}"
                )
            object.__setattr__(self, "sha256", normalized)


class ModelArtifactStore:
    """Fetch, verify, and cache immutable model bundle artifacts from object storage."""

    def __init__(
        self,
        storage: ObjectStorage,
        *,
        cache_dir: Path | None = None,
    ) -> None:
        self._storage = storage
        self._cache_dir = (
            cache_dir
            if cache_dir is not None
            else Path(tempfile.gettempdir()) / "tcg-model-artifacts"
        )

    @property
    def cache_dir(self) -> Path:
        """Root directory holding cached model artifacts."""
        return self._cache_dir

    def cache_path(self, bundle: ModelBundleRecord) -> Path:
        """Deterministic local cache path for ``bundle``."""
        filename = PurePosixPath(bundle.artifact_location).name
        if not filename or filename in {".", ".."}:
            raise ModelArtifactError(
                f"artifact_location must name a file, got {bundle.artifact_location!r}"
            )
        return self._cache_dir / bundle.model_version / filename

    async def fetch(self, bundle: ModelBundleRecord) -> Path:
        """Return a verified local path to ``bundle``'s artifact bytes.

        Cache hits are verified against ``bundle.sha256`` when set; a corrupted
        cached file is discarded and re-fetched from object storage.
        """
        import anyio

        target = self.cache_path(bundle)
        hit = await anyio.to_thread.run_sync(_verified_cache_hit, target, bundle.sha256)
        if hit is not None:
            return hit

        data = await self._storage.get(StorageKey(bundle.artifact_location))
        if bundle.sha256 is not None:
            actual = hashlib.sha256(data).hexdigest()
            if actual != bundle.sha256:
                raise ModelArtifactIntegrityError(
                    f"{bundle.model_version} digest mismatch: expected {bundle.sha256}, "
                    f"got {actual}"
                )

        await anyio.to_thread.run_sync(_write_atomic, target, data)
        return target

    async def resolve_production(
        self,
        connection: AsyncConnection,
        model_name: str,
    ) -> ModelBundleRecord | None:
        """Look up the single ``production`` bundle registered for ``model_name``."""
        row = (
            (
                await connection.execute(
                    sa.select(
                        model_bundles.c.model_name,
                        model_bundles.c.model_version,
                        model_bundles.c.training_dataset_version,
                        model_bundles.c.artifact_location,
                        model_bundles.c.status,
                        model_bundles.c.training_config,
                    ).where(
                        model_bundles.c.model_name == model_name,
                        model_bundles.c.status == ModelStatus.PRODUCTION.value,
                    )
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        return _record_from_row(row)

    async def load_production(
        self,
        connection: AsyncConnection,
        model_name: str,
    ) -> tuple[ModelBundleRecord, Path] | None:
        """Resolve ``model_name``'s active production bundle and fetch it locally."""
        bundle = await self.resolve_production(connection, model_name)
        if bundle is None:
            return None
        path = await self.fetch(bundle)
        return bundle, path


def _record_from_row(row: sa.RowMapping) -> ModelBundleRecord:
    config = row.get("training_config")
    raw_sha = config.get("artifact_sha256") if isinstance(config, Mapping) else None
    sha256 = raw_sha if isinstance(raw_sha, str) and raw_sha.strip() else None
    return ModelBundleRecord(
        model_name=str(row["model_name"]),
        model_version=str(row["model_version"]),
        training_dataset_version=str(row["training_dataset_version"]),
        artifact_location=str(row["artifact_location"]),
        status=ModelStatus(str(row["status"])),
        sha256=sha256,
    )


def _verified_cache_hit(target: Path, expected_sha256: str | None) -> Path | None:
    if not target.is_file():
        return None
    if expected_sha256 is None:
        return target
    if _sha256_file(target) == expected_sha256:
        return target
    target.unlink(missing_ok=True)
    return None


def _write_atomic(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".bundle-", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        tmp_path.replace(target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()
