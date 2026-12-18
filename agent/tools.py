"""Инструменты агента: поиск и подготовка аудио выносятся в рабочий поток."""

from __future__ import annotations

import anyio
from pydantic_ai import RunContext

from yandex_music_download import AudioDownloadError, AudioUnavailableError
from yandex_music_search import TrackMatch

from .outputs import AudioRef, AudioToolResult, TrackOption, TrackRef
from .session import AgentDeps


class TrackSearchError(Exception):
    """Поисковый клиент не смог вернуть список записей."""


def _duration(duration_ms: int | None) -> str:
    if duration_ms is None:
        return "длительность неизвестна"
    minutes, seconds = divmod(duration_ms // 1_000, 60)
    return f"{minutes}:{seconds:02d}"


def _label(
    title: str,
    version: str | None,
    artists: tuple[str, ...],
    release: str | None,
    duration_ms: int | None,
) -> str:
    """Версия добавляется ровно один раз — и только в отображаемую строку."""
    display_title = f"{title} ({version})" if version else title
    artists_text = ", ".join(artists) or "Исполнитель не указан"
    return f"{artists_text} — {display_title} | {release or 'релиз не указан'} | {_duration(duration_ms)}"


def _option_from_match(match: TrackMatch, number: int) -> TrackOption:
    return TrackOption(
        number=number,
        label=_label(match.title, match.version, match.artists, match.release, match.duration_ms),
        track_id=match.track_id,
        title=match.title,
        version=match.version,
        artists=match.artists,
        release=match.release,
        duration_ms=match.duration_ms,
    )


def _option_from_ref(ref: TrackRef, number: int) -> TrackOption:
    return TrackOption(
        number=number,
        label=_label(ref.title, ref.version, ref.artists, ref.release, ref.effective_duration_ms),
        track_id=ref.track_id,
        title=ref.title,
        version=ref.version,
        artists=ref.artists,
        release=ref.release,
        duration_ms=ref.effective_duration_ms,
    )


def _same_track(query: str, ref: TrackRef) -> bool:
    needle = query.strip().casefold()
    if not needle:
        return False
    return needle == ref.query.casefold() or needle == ref.title.casefold()


def _find_option(deps: AgentDeps, track_id: str) -> TrackOption | None:
    for options in deps.search_results.values():
        for option in options:
            if option.track_id == track_id:
                return option
    for ref in deps.context.selected.values():
        if ref.track_id == track_id:
            return _option_from_ref(ref, 1)
    return None


def _is_allowed(deps: AgentDeps, track_id: str) -> bool:
    allowed = {ref.track_id for ref in deps.context.selected.values()}
    for options in deps.search_results.values():
        if len(options) == 1:
            allowed.add(options[0].track_id)
    return track_id in allowed


def _as_audio_ref(value: object, track_id: str) -> AudioRef:
    if isinstance(value, AudioRef):
        audio = value
    elif isinstance(value, dict):
        audio = AudioRef.model_validate(value)
    else:
        audio = AudioRef(audio_id=str(value))
    if not audio.audio_id:
        raise AudioDownloadError("Резолвер вернул пустой audio_id.")
    if audio.track_id is None:
        audio = audio.model_copy(update={"track_id": track_id})
    return audio


async def resolve_track(deps: AgentDeps, track_id: str) -> AudioToolResult:
    """Общая точка подготовки аудио: и инструмент, и ядро идут через неё."""
    cached = deps.resolved.get(track_id)
    if cached is not None:
        return AudioToolResult(ok=True, track_id=track_id, audio_id=cached.audio_id, duration_ms=cached.duration_ms)

    if not _is_allowed(deps, track_id):
        return AudioToolResult(
            ok=False,
            track_id=track_id,
            error_kind="ambiguous",
            message="Запись не выбрана однозначно: сначала покажите пользователю варианты.",
        )

    option = _find_option(deps, track_id)
    duration_ms = option.duration_ms if option else None
    deps.resolve_calls.append(track_id)
    try:
        value = await anyio.to_thread.run_sync(
            lambda: deps.resolve_audio(track_id, duration_ms=duration_ms)
        )
        audio = _as_audio_ref(value, track_id)
    except AudioUnavailableError as error:
        return AudioToolResult(ok=False, track_id=track_id, error_kind="unavailable", message=str(error))
    except AudioDownloadError as error:
        return AudioToolResult(ok=False, track_id=track_id, error_kind="technical", message=str(error))
    except Exception:
        return AudioToolResult(
            ok=False, track_id=track_id, error_kind="technical",
            message="Проверьте подключение и повторите попытку",
        )

    deps.resolved[track_id] = audio
    return AudioToolResult(ok=True, track_id=track_id, audio_id=audio.audio_id, duration_ms=audio.duration_ms)


async def search_tracks(deps: AgentDeps, query: str) -> list[TrackOption]:
    query = query.strip()
    if not query:
        raise ValueError("Пустой поисковый запрос.")

    if query in deps.search_results:
        return deps.search_results[query]

    for ref in deps.context.selected.values():
        if _same_track(query, ref):
            options = [_option_from_ref(ref, 1)]
            deps.search_results.setdefault(query, options)
            return options

    try:
        matches = await anyio.to_thread.run_sync(deps.search, query)
        options = [_option_from_match(match, number) for number, match in enumerate(matches, start=1)]
    except Exception as error:
        raise TrackSearchError("Не удалось выполнить поиск трека. Попробуйте ещё раз.") from error
    deps.search_results[query] = options
    deps.search_calls.append(query)
    return options


async def search_yandex_tool(ctx: RunContext[AgentDeps], query: str) -> list[TrackOption]:
    """Найти до пяти записей; уже выбранный трек не ищется повторно."""
    return await search_tracks(ctx.deps, query)


async def resolve_audio_tool(ctx: RunContext[AgentDeps], track_id: str) -> AudioToolResult:
    """Подготовить аудио по уже выбранному track_id и вернуть audio_id."""
    return await resolve_track(ctx.deps, track_id)
