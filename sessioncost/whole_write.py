"""Write a text file whole or not at all: a full disk or a stop half-way leaves the file that was there."""
from __future__ import annotations

from pathlib import Path

from .fix_files import put


def write_whole(path: Path, text: str, encoding: str = "utf-8", errors: str = "strict") -> None:
    data = text.encode(encoding, errors)
    if path.exists() and not path.is_file():       # /dev/stdout or a pipe: there is no file to replace
        path.write_bytes(data)
    else:
        put(path, data)
