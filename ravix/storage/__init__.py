"""Storage-пакет: файлы на Global Volume без СУБД (блок 01 доски)."""

from .files import Storage, TrackFiles, new_id

__all__ = ["Storage", "TrackFiles", "new_id"]
