"""Notices: how another program on this machine tells the human something.

A program drops a UTF-8 ``.txt`` file into ``.runtime/notices/`` and the mesh
announces it on every listening channel, then deletes it. The LeadCollector
says this way that it paused its campaigns. Files, not the control port: the
sender needs no control token, and a notice left while the mesh was down is
announced when it comes back.

A notice is text for the human only. No agent or model reads it. Write the
file under another name and rename it, so it is never read half written.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

logger = logging.getLogger(__name__)

CHECK_SECONDS = 10.0
MAX_CHARS = 2000
MAX_BYTES = MAX_CHARS * 4


def take_notices(directory: Path) -> list[str]:
    """Read and delete what is waiting, oldest name first. Deleted before it
    is announced: a file that cannot be deleted must not repeat forever."""
    texts: list[str] = []
    for path in sorted(directory.glob("*.txt")):
        try:
            with path.open("rb") as stream:
                raw = stream.read(MAX_BYTES)
            path.unlink()
        except OSError as exc:
            logger.warning("notice %s could not be taken: %s", path.name, exc)
            continue
        text = raw.decode("utf-8-sig", errors="replace").strip()[:MAX_CHARS]
        if text:
            texts.append(text)
    return texts


async def watch_notices(directory: Path, announce: Callable[[str], Awaitable[None]]) -> None:
    while True:
        try:
            for text in await asyncio.to_thread(take_notices, directory):
                logger.info("notice: %s", text)
                await announce(text)
        except Exception:  # noqa: BLE001 - the loop outlives one bad check
            logger.exception("the notice check failed")
        await asyncio.sleep(CHECK_SECONDS)
