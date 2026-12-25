"""Wait for owned work in tests without imposing it on catalog consumers."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from gravityroute.application.model_catalog import read_model_catalog
from gravityroute.application.ports import ModelCatalogPort
from gravityroute.core.async_rwlock import AsyncReadWriteLock
from gravityroute.runtime.provider_manager import ProviderRuntimeManager


class FileCatalogPublisher:
    """Write the published model references to one JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def publish(self, runtime: ModelCatalogPort) -> None:
        refs = [
            model.provider_model_ref for model in read_model_catalog(runtime).models
        ]
        self.path.write_text(json.dumps(refs), encoding="utf-8")


async def finish_discovery(manager: ProviderRuntimeManager) -> None:
    await manager._start_pass(manager._current)


async def finish_publication(manager: ProviderRuntimeManager) -> None:
    task = manager._publication_task
    if task is not None:
        await task


def pause_next_write(monkeypatch: pytest.MonkeyPatch, lock: AsyncReadWriteLock):
    """Pause one operation before ownership, allowing a later action to overtake it."""
    entered, release = asyncio.Event(), asyncio.Event()
    original = lock.write
    first = True

    @asynccontextmanager
    async def held():
        nonlocal first
        if first:
            first = False
            entered.set()
            await release.wait()
        async with original():
            yield

    monkeypatch.setattr(lock, "write", held)
    return entered, release
