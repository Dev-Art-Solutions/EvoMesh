"""Notices another local program leaves for the human (notices.py)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from evomesh.notices import MAX_CHARS, take_notices, watch_notices


def test_notices_are_taken_once_oldest_first(tmp_path: Path) -> None:
    directory = tmp_path / "notices"
    directory.mkdir()
    (directory / "a-2.txt").write_text("second", encoding="utf-8")
    (directory / "a-1.txt").write_text("Кампаниите са на пауза", encoding="utf-8")
    (directory / "a-3.txt").write_text("  \n", encoding="utf-8")
    (directory / "a-4.tmp").write_text("half writ", encoding="utf-8")

    assert take_notices(directory) == ["Кампаниите са на пауза", "second"]
    assert [path.name for path in directory.iterdir()] == ["a-4.tmp"]
    assert take_notices(directory) == []


def test_a_missing_directory_is_no_notices_and_a_long_one_is_cut(tmp_path: Path) -> None:
    assert take_notices(tmp_path / "none") == []
    (tmp_path / "long.txt").write_text("я" * 50_000, encoding="utf-8")
    assert take_notices(tmp_path) == ["я" * MAX_CHARS]


async def test_the_watch_announces_what_was_left(tmp_path: Path) -> None:
    (tmp_path / "left.txt").write_text("left while the mesh was down", encoding="utf-8")
    heard: asyncio.Queue[str] = asyncio.Queue()
    task = asyncio.create_task(watch_notices(tmp_path, heard.put))
    try:
        assert await asyncio.wait_for(heard.get(), 5) == "left while the mesh was down"
    finally:
        task.cancel()
