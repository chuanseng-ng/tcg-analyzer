"""Unit tests for ModelArtifactStore — verified caching of registered model bundles."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import pytest
from tcg_api.models.store import (
    ModelArtifactError,
    ModelArtifactIntegrityError,
    ModelArtifactStore,
    ModelBundleRecord,
)
from tcg_api.models.tables import ModelStatus
from tcg_shared.storage import InMemoryObjectStorage, ObjectNotFound, StorageKey


def _bundle(
    *,
    location: str = "model-bundles/grading-psa-v0.2.0/weights.onnx",
    version: str = "grading-psa-v0.2.0",
    sha256: str | None = None,
) -> ModelBundleRecord:
    return ModelBundleRecord(
        model_name="grading-psa",
        model_version=version,
        training_dataset_version="pokemon-condition-v0.2.0",
        artifact_location=location,
        status=ModelStatus.PRODUCTION,
        sha256=sha256,
    )


def test_fetch_downloads_verifies_and_caches_artifact(tmp_path: Path) -> None:
    async def scenario() -> None:
        payload = b"onnx-model-weights-v1"
        digest = hashlib.sha256(payload).hexdigest()
        storage = InMemoryObjectStorage()
        key = StorageKey("model-bundles/grading-psa-v0.2.0/weights.onnx")
        await storage.put(key, payload, content_type="application/octet-stream")

        store = ModelArtifactStore(storage, cache_dir=tmp_path)
        bundle = _bundle(sha256=digest)

        first = await store.fetch(bundle)
        assert first.is_file()
        assert first.read_bytes() == payload

        # Second fetch is served from cache even if the object is removed from storage.
        await storage.delete(key)
        second = await store.fetch(bundle)
        assert second == first
        assert second.read_bytes() == payload

    asyncio.run(scenario())


def test_fetch_refuses_corrupt_download_and_does_not_cache(tmp_path: Path) -> None:
    async def scenario() -> None:
        storage = InMemoryObjectStorage()
        key = StorageKey("model-bundles/grading-psa-v0.2.0/weights.onnx")
        await storage.put(key, b"tampered-bytes", content_type="application/octet-stream")

        store = ModelArtifactStore(storage, cache_dir=tmp_path)
        bundle = _bundle(sha256="0" * 64)

        with pytest.raises(ModelArtifactIntegrityError, match="digest mismatch"):
            await store.fetch(bundle)

        assert not store.cache_path(bundle).exists()

    asyncio.run(scenario())


def test_fetch_repairs_corrupted_local_cache_from_storage(tmp_path: Path) -> None:
    async def scenario() -> None:
        good = b"valid-model-weights"
        digest = hashlib.sha256(good).hexdigest()
        storage = InMemoryObjectStorage()
        key = StorageKey("model-bundles/grading-psa-v0.2.0/weights.onnx")
        await storage.put(key, good, content_type="application/octet-stream")

        store = ModelArtifactStore(storage, cache_dir=tmp_path)
        bundle = _bundle(sha256=digest)
        cached = store.cache_path(bundle)
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(b"corrupted-disk-bytes")

        repaired = await store.fetch(bundle)
        assert repaired == cached
        assert repaired.read_bytes() == good

    asyncio.run(scenario())


def test_fetch_propagates_missing_object(tmp_path: Path) -> None:
    async def scenario() -> None:
        store = ModelArtifactStore(InMemoryObjectStorage(), cache_dir=tmp_path)
        with pytest.raises(ObjectNotFound):
            await store.fetch(_bundle())

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("version", "location", "sha256"),
    [
        ("grading-psa-latest", "model-bundles/a/weights.onnx", None),
        ("grading-psa-v0.2.0", "model-bundles/latest/weights.onnx", None),
        ("grading-psa-v0.2.0", "../escape/weights.onnx", None),
        ("grading-psa-v0.2.0", "/etc/passwd", None),
        ("grading-psa-v0.2.0", "   ", None),
        ("grading-psa-v0.2.0", "model-bundles/a/weights.onnx", "not-hex"),
    ],
)
def test_bundle_record_rejects_unsafe_references(
    version: str,
    location: str,
    sha256: str | None,
) -> None:
    with pytest.raises(ModelArtifactError):
        _bundle(version=version, location=location, sha256=sha256)
