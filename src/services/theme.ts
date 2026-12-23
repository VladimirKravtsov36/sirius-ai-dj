/**
 * Тема оформления: 'ember' (классическая) или 'night'.
 *
 * В исходной версии смена темы дополнительно подменяла изображения енота.
 * В React-версии все изображения убраны из разметки (они не отображались),
 * поэтому тема управляет только CSS-переменными и цветом темы браузера.
 */

export type ThemeName = 'ember' | 'night';

const THEME_KEY = 'mixdj-theme';

export function applyTheme(theme: string, save: boolean): ThemeName {
  const name: ThemeName = theme === 'night' ? 'night' : 'ember';
  document.documentElement.dataset.theme = name;
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', name === 'night' ? '#150d36' : '#1f1010');
  if (save) {
    try {
      localStorage.setItem(THEME_KEY, name);
    } catch {
      /* приватный режим — тема просто не сохранится */
    }
  }
  return name;
}

/** При старте: как в исходнике — всегда классическая тема, сохранённая сбрасывается. */
export function initTheme(): void {
  try {
    document.documentElement.dataset.theme = 'ember';
    localStorage.removeItem(THEME_KEY);
  } catch {
    /* localStorage может быть недоступен */
  }
  applyTheme('ember', false);
}
