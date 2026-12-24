/**
 * Музыкальный плеер (result-card): винил, название, перемотка, транспорт.
 *
 * Все состояние — в PlayerContext, поэтому плеер без потерь переносится между
 * студией и коллекцией: компонент можно отрисовать в любом слоте, воспроизведение
 * (единый таймер в провайдере) продолжается.
 *
 * Раскладка транспорта: [Сохранить] [пред.] [▶/❚❚] [след.] [Скачать] —
 * кнопка паузы центральная (сетка из CSS), сохранение и скачивание по бокам.
 */

import { memo } from 'react';
import { usePlayerCore, usePlayhead } from '../../context/PlayerContext';
import { formatTime } from '../../utils/format';
import { IconVolume } from '../ui/icons';

export const MusicPlayer = memo(function MusicPlayer() {
  const {
    currentMix,
    playing,
    togglePlay,
    prevMix,
    nextMix,
    toggleSave,
    downloadCurrent,
    seek,
    duration,
  } = usePlayerCore();
  const playhead = usePlayhead();

  if (!currentMix) return null;

  return (
    <div className="result-card show" id="result">
      <div className="player-heading">
        <span className="player-kicker">ВАШ СОБСТВЕННЫЙ МИКС</span>
        <span className="player-live">
          <i /> МИКС ГОТОВ
        </span>
      </div>

      <div className="vinyl-stage">
        {/* Пластинка в том же виде, что на главной странице (ravix-vinyl) */}
        <div className={`ravix-vinyl player-vinyl${playing ? ' spinning' : ''}`}>
          <div className="ravix-vinyl-grooves" />
          <div className="ravix-vinyl-shine" />
          <div className="ravix-vinyl-label">
            <span className="ravix-label-top">RAVIX · STUDIO</span>
            <span className="ravix-label-mark">R</span>
            <span className="ravix-label-bottom">SIDE A — 33⅓ RPM</span>
          </div>
          <div className="ravix-vinyl-spindle" />
        </div>
        <div className="tonearm" />
      </div>

      {/* Название, перемотка и транспорт идут потоком: длинное название
          переносится на несколько строк и сдвигает полосу вниз, не наезжая на неё. */}
      <div className="player-body">
        <div className="player-track-info">
          <h3>{currentMix.name}</h3>
          <span className="track-source-label">ТРЕКИ / ИНСПИРАЦИЯ</span>
          <p>{currentMix.source}</p>
        </div>

        <div className="seek-area">
          <input
            id="seekBar"
            type="range"
            min={0}
            max={duration}
            value={playhead}
            onChange={(e) => seek(Number(e.target.value))}
            aria-label="Перемотка микса"
          />
          <div className="seek-times">
            <span>{formatTime(playhead)}</span>
            <span>{formatTime(duration)}</span>
          </div>
        </div>

        <div className="player-controls">
          <button className="small-btn save-control" onClick={toggleSave} type="button">
            {currentMix.saved ? '♥ Сохранено' : '♡ Сохранить'}
          </button>
          <button
            className="small-btn track-skip"
            onClick={prevMix}
            aria-label="Предыдущий трек"
            title="Предыдущий трек"
            type="button"
          >
            |◀
          </button>
          <button
            className="main-play"
            onClick={togglePlay}
            aria-label={playing ? 'Пауза' : 'Воспроизвести'}
            type="button"
          >
            {playing ? 'Ⅱ' : '▶'}
          </button>
          <button
            className="small-btn track-skip"
            onClick={nextMix}
            aria-label="Следующий трек"
            title="Следующий трек"
            type="button"
          >
            ▶|
          </button>
          <button className="small-btn download-control" onClick={downloadCurrent} type="button">
            ↓ Скачать
          </button>
        </div>
      </div>

      <VolumeRow />
    </div>
  );
});

const VolumeRow = memo(function VolumeRow() {
  const { volume, setVolume } = usePlayerCore();
  return (
    <div className="volume-row">
      <IconVolume />
      <input
        id="volumeRange"
        type="range"
        min={0}
        max={100}
        value={volume}
        style={{ ['--vol' as string]: `${volume}%` }}
        onChange={(e) => setVolume(Number(e.target.value))}
        aria-label="Громкость"
      />
    </div>
  );
});
