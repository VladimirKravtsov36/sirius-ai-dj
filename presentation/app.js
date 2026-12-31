(() => {
  const slides = [...document.querySelectorAll('.slide')];
  const total = slides.length;
  const progress = document.getElementById('hudProgress');
  const count = document.getElementById('hudCount');
  const prevBtn = document.getElementById('prevBtn');
  const nextBtn = document.getElementById('nextBtn');
  const fsBtn = document.getElementById('fsBtn');
  const audio = document.getElementById('closingAudio');
  const player = document.getElementById('player');
  const playBtn = document.getElementById('playTrack');
  const trackTime = document.getElementById('trackTime');

  let current = 0;

  document.documentElement.style.setProperty('--total', String(total));

  function fit() {
    const s = Math.min(window.innerWidth / 1920, window.innerHeight / 1080);
    document.documentElement.style.setProperty('--s', String(s));
  }

  function go(index, { updateHash = false } = {}) {
    const next = Math.max(0, Math.min(total - 1, index));
    current = next;
    slides.forEach((slide, i) => slide.classList.toggle('active', i === next));
    if (progress) progress.style.width = `${((next + 1) / total) * 100}%`;
    if (count) count.textContent = `${String(next + 1).padStart(2, '0')} / ${String(total).padStart(2, '0')}`;
    document.body.dataset.slide = String(next + 1);
    if (updateHash) {
      try {
        history.replaceState(null, '', `#${next + 1}`);
      } catch {
        /* file:// — не критично */
      }
    }
    // Останавливаем анимации баров, когда уходим с последнего слайда? Нет: трек может играть фоном.
  }

  function next() { go(current + 1, { updateHash: true }); }
  function prev() { go(current - 1, { updateHash: true }); }

  window.addEventListener('resize', fit);
  document.addEventListener('keydown', (e) => {
    if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
    switch (e.key) {
      case 'ArrowRight':
      case 'ArrowDown':
      case 'PageDown':
      case ' ':
        e.preventDefault();
        next();
        break;
      case 'ArrowLeft':
      case 'ArrowUp':
      case 'PageUp':
        e.preventDefault();
        prev();
        break;
      case 'Home':
        e.preventDefault();
        go(0, { updateHash: true });
        break;
      case 'End':
        e.preventDefault();
        go(total - 1, { updateHash: true });
        break;
      case 'f':
      case 'F':
        e.preventDefault();
        toggleFullscreen();
        break;
      default:
        break;
    }
  });

  prevBtn?.addEventListener('click', prev);
  nextBtn?.addEventListener('click', next);

  function toggleFullscreen() {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen?.().catch(() => {});
    } else {
      document.exitFullscreen?.().catch(() => {});
    }
  }
  fsBtn?.addEventListener('click', toggleFullscreen);

  // Свайпы на тач-экранах.
  let touchX = null;
  document.addEventListener('touchstart', (e) => {
    touchX = e.touches[0]?.clientX ?? null;
  }, { passive: true });
  document.addEventListener('touchend', (e) => {
    if (touchX == null) return;
    const dx = (e.changedTouches[0]?.clientX ?? touchX) - touchX;
    touchX = null;
    if (Math.abs(dx) > 60) (dx < 0 ? next : prev)();
  }, { passive: true });

  // Плеер финального трека.
  function formatTime(sec) {
    if (!Number.isFinite(sec)) return '0:00';
    const s = Math.max(0, Math.floor(sec));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  }
  function renderTime() {
    if (!trackTime || !audio) return;
    const totalSec = Number.isFinite(audio.duration) ? audio.duration : 21;
    trackTime.textContent = `${formatTime(audio.currentTime)} / ${formatTime(totalSec)}`;
  }
  function setPlayingUI(playing) {
    player?.classList.toggle('playing', playing);
    if (playBtn) playBtn.setAttribute('aria-label', playing ? 'Пауза' : 'Воспроизвести финальный трек');
  }
  playBtn?.addEventListener('click', async () => {
    if (!audio) return;
    if (audio.paused) {
      try {
        await audio.play();
        setPlayingUI(true);
      } catch {
        setPlayingUI(false);
      }
    } else {
      audio.pause();
      setPlayingUI(false);
    }
  });
  audio?.addEventListener('ended', () => {
    setPlayingUI(false);
    audio.currentTime = 0;
    renderTime();
  });
  audio?.addEventListener('timeupdate', renderTime);
  audio?.addEventListener('loadedmetadata', renderTime);
  audio?.addEventListener('pause', () => setPlayingUI(false));
  audio?.addEventListener('play', () => setPlayingUI(true));

  // Стартовый слайд: ?slide=N или #N.
  const params = new URLSearchParams(location.search);
  let start = 0;
  if (params.has('slide')) start = Number(params.get('slide')) - 1;
  else if (location.hash) start = Number(location.hash.slice(1)) - 1;
  if (!Number.isFinite(start)) start = 0;

  fit();
  go(start);
  renderTime();
  window.__deck = { go, next, prev, total };
  document.documentElement.classList.add('ready');
})();
