"""Вход по общему паролю и cookie-сессии (блок 06 §01).

Один пароль на всех (env `RAVIX_PASSWORD`), у каждого браузера свой `sid`.
Cookie живёт 90 дней у клиента, поэтому сервер обязан узнавать sid и после
своего перезапуска (чек-лист задачи 3: «после перезапуска доступны чаты»).
Реестр — на диске: каталог `sessions/{sid}/`, он же пространство чатов.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from pathlib import Path

COOKIE_NAME = "ravix"
COOKIE_MAX_AGE_S = 90 * 24 * 3600  # 90 дней

_SAFE_SID = re.compile(r"^[0-9a-f]{32}$")


def sid_for_password(password: str) -> str:
    """Стабильный sid по паролю (без cookie): один пароль — одно пространство чатов."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()[:32]


class Sessions:
    def __init__(self, password: str, registry_dir: Path | None = None) -> None:
        if not password:
            raise RuntimeError("RAVIX_PASSWORD не задан — вход невозможен")
        self._password = password
        self._registry = Path(registry_dir) if registry_dir else None
        self._sids: dict[str, float] = {}  # sid -> created_ts (текущий процесс)

    def login(self, password: str) -> str | None:
        """Верный пароль → новый sid; неверный → None (401)."""
        if not hmac.compare_digest(password.encode("utf-8"), self._password.encode("utf-8")):
            return None
        sid = secrets.token_hex(16)
        self._sids[sid] = time.time()
        if self._registry is not None:
            self._registry.joinpath(sid).mkdir(parents=True, exist_ok=True)
        return sid

    def valid(self, sid: str | None) -> bool:
        """Cookie сохраняется у клиента дольше жизни процесса — смотрим и на диск."""
        if not sid or not _SAFE_SID.fullmatch(sid):
            return False
        return sid in self._sids or (
            self._registry is not None and self._registry.joinpath(sid).is_dir())

    def drop(self, sid: str) -> None:
        self._sids.pop(sid, None)
