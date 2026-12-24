"""HTTP-клиент к ACE-Step XL Turbo (блок 06 §03): release_task → query_result → /v1/audio.

Пресет блока 05 зафиксирован доской. Имена полей сверены с исходниками сервера
(`release_task_models.py`): шаги называются `inference_steps`, а не `infer_steps`,
как напечатано в блоке 05 доски. Клиент асинхронный: блокирующие вызовы из
корутин JobManager не останавливают обработку других чатов (ревью P2).
"""

from __future__ import annotations

import httpx

DEFAULT_TIMEOUT_S = 60.0

# Единый пресет генерации (блок 05 доски); от песни к песне меняются только
# src_audio/lyrics/vocal_language/prompt и пути к файлам.
COVER_PRESET: dict = {
    "model": "acestep-v15-xl-turbo",
    "task_type": "cover",
    "audio_cover_strength": 0.5,
    "cover_noise_strength": 0,
    "inference_steps": 8,
    "guidance_scale": 1,
    "shift": 3,
    "instrumental": False,
    "thinking": False,
    "use_format": False,
    "use_cot_caption": False,
    "use_cot_language": False,
    "use_random_seed": False,
    "seed": 20261219,
    "batch_size": 1,
    "audio_format": "wav",
}

# Режим замены только слов песни (relyrics_by_text): cover-nofsq с силой 0.7.
# Сырые латенты source (без FSQ-квантования) держат мелодию и аранжировку
# неизменной, модель подхватывает новый текст поверх. Остальные поля — как в
# COVER_PRESET; остальные операции идут стандартным cover-пресетом.
RELYRICS_PRESET: dict = {
    **COVER_PRESET,
    "task_type": "cover-nofsq",
    "audio_cover_strength": 0.7,
}

# Операция агента (plan["operation"]) → пресет генерации.
OPERATION_PRESETS: dict = {
    "relyrics_by_text": RELYRICS_PRESET,
}


class AceStepError(Exception):
    """Ошибка ACE-Step; `kind` для рецепта и событий чата.

    `timeout`/`network` при запуске означают потерянный ответ: судьба задачи
    неизвестна (ACE-Step мог её принять) — клиент такие отличает от
    подтверждённого отказа.
    """

    def __init__(self, kind: str, detail: str = "") -> None:
        super().__init__(detail or kind)
        self.kind = kind
        self.detail = detail


class AceStepClient:
    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        # Наш ACE-Step на RunPod работает без ключа (решение Ани, 23.12):
        # заголовок ставим только если ключ задан.
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            transport=transport,
            timeout=timeout,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def health(self) -> dict:
        data = await self._request("GET", "/health")
        return data

    @staticmethod
    def build_cover_payload(
        *,
        src_audio_path: str,
        reference_audio_path: str | None,
        prompt: str,
        lyrics: str,
        vocal_language: str,
        operation: str = "cover",
    ) -> dict:
        """Полный запрос к /release_task: пресет по операции + данные кавера.

        `operation` — операция из плана агента (plan["operation"]).
        relyrics_by_text идёт через RELYRICS_PRESET (cover-nofsq, 0.7):
        музыка source не меняется, заменяются только слова, референса нет —
        `reference_audio_path=None` исключает поле из payload. Остальные
        операции — стандартный COVER_PRESET с двумя аудио.
        """
        preset = OPERATION_PRESETS.get(operation, COVER_PRESET)
        payload = {
            **preset,
            "src_audio_path": src_audio_path,
            "prompt": prompt,
            "lyrics": lyrics,
            "vocal_language": vocal_language,
        }
        if reference_audio_path is not None:
            payload["reference_audio_path"] = reference_audio_path
        return payload

    async def release_cover(self, payload: dict) -> str:
        """Отправить cover-задачу, вернуть task_id."""
        data = await self._request("POST", "/release_task", json=payload)
        task_id = (data or {}).get("task_id")
        if not task_id:
            raise AceStepError("bad_response", "В ответе нет task_id")
        return str(task_id)

    async def query_result(self, task_id: str) -> dict:
        """Строка результата: status 0 — в работе, 1 — готово, другое — ошибка.

        Сверяем task_id ответа (блок 06 §03): строка должна быть про нашу задачу.
        """
        data = await self._request("POST", "/query_result",
                                   json={"task_id_list": [task_id]})
        rows = data if isinstance(data, list) else (data or {}).get("results") or []
        if not rows:
            raise AceStepError("bad_response", f"Нет результата по {task_id}")
        row = rows[0]
        if str(row.get("task_id", "")) != task_id:
            raise AceStepError("bad_response",
                               f"task_id не совпал: ждали {task_id}, пришли {row.get('task_id')}")
        return row

    async def download_audio(self, file_query: str) -> bytes:
        """Скачать WAV по ссылке из результата (`/v1/audio?path=...`)."""
        try:
            response = await self._http.get(file_query)
        except httpx.TimeoutException as exc:
            raise AceStepError("timeout", f"Не дождались аудио: {exc}") from exc
        except httpx.HTTPError as exc:
            raise AceStepError("network", f"Не удалось скачать аудио: {exc}") from exc
        if response.status_code == 401:
            raise AceStepError("auth", "ACE-Step отклонил ключ (401)")
        if response.status_code != 200:
            raise AceStepError("bad_response", f"GET {file_query} → HTTP {response.status_code}")
        return response.content

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise AceStepError("timeout", f"ACE-Step не ответил вовремя: {exc}") from exc
        except httpx.HTTPError as exc:
            raise AceStepError("network", f"ACE-Step недоступен: {exc}") from exc
        if response.status_code == 401:
            raise AceStepError("auth", "ACE-Step отклонил ключ (401)")
        try:
            body = response.json()
        except ValueError as exc:
            raise AceStepError("bad_response", f"Ответ не JSON: HTTP {response.status_code}") from exc
        if response.status_code != 200 or body.get("code") not in (None, 200) or body.get("error"):
            raise AceStepError("bad_response", f"{method} {path} → {body}")
        return body.get("data") or {}
