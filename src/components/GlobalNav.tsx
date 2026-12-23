/** Закреплённая верхняя навигация RAVIX: «О нас», «Студия», «Коллекция». */

import { memo } from 'react';
import { useUI } from '../context/UIContext';

const SECTIONS = [
  { id: 'about', label: 'О нас' },
  { id: 'studio', label: 'Студия' },
  { id: 'collection', label: 'Коллекция' },
] as const;

export const GlobalNav = memo(function GlobalNav() {
  const { view, goView } = useUI();

  return (
    <header className="ravix-global-nav" aria-label="Основная навигация">
      <a
        className="ravix-global-brand"
        href="#about"
        onClick={(e) => {
          e.preventDefault();
          goView('about');
        }}
      >
        RAVIX
      </a>
      <nav aria-label="Разделы сайта">
        {SECTIONS.map((section) => (
          <a
            key={section.id}
            href={section.id === 'about' ? '#about' : '#workspace'}
            data-section={section.id}
            aria-current={view === section.id ? 'page' : undefined}
            onClick={(e) => {
              e.preventDefault();
              goView(section.id);
            }}
          >
            {section.label}
          </a>
        ))}
      </nav>
    </header>
  );
});
