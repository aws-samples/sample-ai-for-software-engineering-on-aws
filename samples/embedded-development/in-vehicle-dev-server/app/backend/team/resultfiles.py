"""Files in a results folder. Check containers run the project's code and write that folder, so what the app finds
there may be a link out of the run, a FIFO or a folder: the app reads only a regular file, without following a link
or waiting on it, and writes only a file it has just made."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path
from typing import BinaryIO


def read_text(path: Path | str) -> str | None:
    """The text of the regular file at *path*; None for anything else there (or nothing)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (OSError, ValueError):
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):  # asked first: fdopen raises on a folder's descriptor
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read().decode("utf-8", "replace")
    except OSError:
        return None
    finally:
        os.close(fd)


def remove(path: Path | str) -> None:
    """Take away whatever is at *path* (a link itself, not what it leads to)."""
    path = Path(path)
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def create(path: Path | str) -> BinaryIO:
    """A new regular file at *path*, open for writing."""
    remove(path)
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644), "wb")


def write_text(path: Path | str, text: str) -> None:
    with create(path) as f:
        f.write(text.encode("utf-8"))


def is_plain(path: Path | str, under: Path | str) -> bool:
    """*path* is a regular file below *under* with no link on the way down from it."""
    path, under = Path(path), Path(under)
    if not path.is_relative_to(under):
        return False
    step = under
    for part in path.relative_to(under).parts:
        step = step / part
        if step.is_symlink():
            return False
    return path.is_file()
