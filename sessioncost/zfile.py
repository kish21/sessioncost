"""Open a log that may be zstd-compressed (Codex packs older threads as rollout-*.jsonl.zst).

No hard dependency: Python 3.14+ has `compression.zstd` built in; on older Python the optional `zstandard` package
(BSD-3-Clause) is used when installed. Without either, compressed files are skipped and `zstd_note` says so.
"""
from __future__ import annotations

import functools
import io
import sys
from pathlib import Path
from typing import IO


@functools.lru_cache(maxsize=1)                     # a failed import is slow; looked up once per run
def _module():
    try:
        from compression import zstd   # Python 3.14+
        return zstd
    except ImportError:
        pass
    try:
        import zstandard               # optional: pip install zstandard
        return zstandard
    except ImportError:
        pass
    if sys.flags.no_site:              # the plugin's starter runs Python with -S (fast start): add the package folders
        import site                    # only, never site.main(): that runs the slow start-up add-ons after all
        for d in [site.getusersitepackages(), *site.getsitepackages()]:
            if d not in sys.path:
                sys.path.append(d)
        try:
            import zstandard
            return zstandard
        except ImportError:
            pass
    return None


def can_unpack() -> bool:
    return _module() is not None


def is_zst(path: Path) -> bool:
    return path.suffix == ".zst"


def open_text(path: Path) -> IO[str]:
    """The file as text, unpacked if it ends in .zst. Raises OSError when it cannot be unpacked."""
    if not is_zst(path):
        return path.open(encoding="utf-8", errors="replace")
    m = _module()
    if m is None:
        raise OSError(f"{path.name} is compressed: {zstd_hint()}")
    try:
        if m.__name__ == "compression.zstd":
            stream = m.open(path, "rb")
        else:
            raw_fh = path.open("rb")
            try:
                stream = m.ZstdDecompressor().stream_reader(raw_fh, closefd=True, read_across_frames=True)
            except Exception:
                raw_fh.close()
                raise
    except Exception as e:             # a broken file must not stop the others
        raise OSError(f"{path.name}: {e}") from e
    return io.TextIOWrapper(io.BufferedReader(_Unpacked(stream, path.name), 1 << 16), encoding="utf-8", errors="replace")


class _Unpacked(io.RawIOBase):
    """The unpacked bytes. A file cut in the middle ends there and keeps what came before; one that gives nothing is an OSError."""

    def __init__(self, stream, name: str):
        self._stream, self._name, self._some = stream, name, False

    def readable(self) -> bool:
        return True

    def readinto(self, into) -> int:
        try:
            data = self._stream.read(len(into))
        except Exception as e:                # each library has its own error for a broken file
            if self._some:
                return 0
            raise OSError(f"{self._name}: {e}") from e
        self._some = self._some or bool(data)
        into[:len(data)] = data
        return len(data)

    def close(self) -> None:
        if not self.closed:
            self._stream.close()
        super().close()


def zstd_hint() -> str:
    # the Python that runs SessionCost (installer and npm keep a private one): a bare "pip" may be another Python
    return f'to read them, run "{sys.executable}" -m pip install zstandard (free), or use Python 3.14 or newer'


def codex_note(before: str = "", after: str = "") -> str:
    """The `zstd_note` for this machine's Codex folder, wrapped in `before`/`after`; "" when nothing is left out."""
    from .locate import codex_unreadable
    note = zstd_note(codex_unreadable())
    return f"{before}{note}{after}" if note else ""


def zstd_note(skipped: int) -> str:
    return (f"{skipped} older Codex chat{'s are' if skipped != 1 else ' is'} compressed and not shown: "
            f"{zstd_hint()}.") if skipped else ""
