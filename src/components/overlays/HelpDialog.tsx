/** Окно «Как пользоваться RAVIX» — шесть разделов с примерами запросов. */

import { memo, useEffect, useRef, useState } from 'react';
import { useUI } from '../../context/UIContext';
import { IconHeadphones, IconWarning } from '../ui/icons';

export const HelpDialog = memo(function HelpDialog() {
  const ui = useUI();
  const open = ui.helpOpen;
  const [visible, setVisible] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);
  const okRef = useRef<HTMLButtonElement>(null);
  const prevFocus = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;
    prevFocus.current = document.activeElement as HTMLElement | null;
    const frame = requestAnimationFrame(() => setVisible(true));
    const timer = window.setTimeout(() => {
      if (bodyRef.current) bodyRef.current.scrollTop = 0;
      okRef.current?.focus();
    }, 80);
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
      setVisible(false);
      prevFocus.current?.focus?.();
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') ui.setHelpOpen(false);
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, [open, ui]);

  if (!open) return null;

  const close = () => ui.setHelpOpen(false);

  return (
    <div
      className={`help-overlay${visible ? ' open' : ''}`}
      onPointerDown={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="help-card" role="dialog" aria-modal="true" aria-labelledby="helpTitle">
        <button type="button" className="help-close" aria-label="Закрыть" onClick={close}>
          ✕
        </button>
        <div className="help-head">
          <div className="help-icon" aria-hidden="true">
            <IconHeadphones />
          </div>
          <h3 id="helpTitle">Как пользоваться RAVIX</h3>
          <p className="help-lead">
            RAVIX — это твой персональный ИИ-диджей, который превращает твои музыкальные идеи в
            готовые миксы и новые версии песен. Просто опиши, что хочешь услышать, а RAVIX
            постарается создать это для тебя.
          </p>
        </div>
        <div className="help-body" ref={bodyRef}>
          <HelpSection num={1} title="Создай микс из любимых песен">
            <p>Напиши названия песен и исполнителей, которых хочешь объединить.</p>
            <p>
              Ты можешь смешивать две, три или даже больше композиций, накладывать их друг на
              друга, создавать плавные переходы или необычные сочетания.
            </p>
            <HelpExample>
              «Смешай The Weeknd — Blinding Lights и Dua Lipa — Levitating. Сделай энергичный
              танцевальный микс с плавными переходами».
            </HelpExample>
          </HelpSection>

          <HelpSection num={2} title="Измени любую песню">
            <p>Хочешь услышать знакомую композицию по-новому? Просто расскажи ИИ, что нужно изменить.</p>
            <p>Можно попросить:</p>
            <HelpList
              items={[
                'Добавить глубокий бас.',
                'Ускорить или замедлить темп.',
                'Сделать электронную или клубную версию.',
                'Изменить настроение и атмосферу.',
                'Изменить звучание инструментов.',
              ]}
            />
            <HelpExample>
              «Переделай Imagine Dragons — Believer в мощный клубный трек с глубоким басом».
            </HelpExample>
          </HelpSection>

          <HelpSection num={3} title="Экспериментируй с голосами">
            <p>Хочешь услышать песню в необычном исполнении?</p>
            <p>
              Можно создавать вокальные эксперименты, менять характер звучания вокала и пробовать
              исполнение в другом стиле.
            </p>
            <HelpExample>
              «Сделай кавер этой песни с другим типом вокала, сохрани мелодию и ритм».
            </HelpExample>
            <div className="help-note">
              <IconWarning />
              <span>Используй голоса других людей только с их разрешения.</span>
            </div>
          </HelpSection>

          <HelpSection num={4} title="Дорабатывай результат">
            <p>Не понравился какой-то момент? Не нужно начинать всё заново!</p>
            <p>Просто напиши ИИ, что хочешь исправить. Например:</p>
            <HelpList
              items={[
                '«Сделай переход между песнями плавнее».',
                '«Добавь больше баса».',
                '«Убери резкий момент в середине».',
                '«Сделай вторую половину энергичнее».',
                '«Добавь больше электронных эффектов».',
              ]}
            />
            <p>RAVIX учтёт твои пожелания и попробует улучшить результат.</p>
          </HelpSection>

          <HelpSection num={5} title="Сохраняй свои миксы">
            <p>Когда результат готов, ты можешь:</p>
            <HelpList
              items={[
                'Прослушать готовую композицию.',
                'Скачать аудиофайл.',
                'Сохранить микс в свою коллекцию.',
                'Возвращаться к своим работам и слушать их снова.',
              ]}
            />
          </HelpSection>

          <HelpSection num={6} title="Дай волю фантазии!">
            <p>
              Необязательно знать профессиональные DJ-термины. Пиши обычными словами, описывай
              настроение, звучание и желаемый результат.
            </p>
          </HelpSection>
        </div>
        <div className="help-foot">
          <button ref={okRef} type="button" className="help-ok" onClick={close}>
            Понятно, поехали!
          </button>
        </div>
      </div>
    </div>
  );
});

function HelpSection({
  num,
  title,
  children,
}: {
  num: number;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="help-sec">
      <div className="help-sec-head">
        <span className="help-num" aria-hidden="true">
          {num}
        </span>
        <h4>{title}</h4>
      </div>
      {children}
    </section>
  );
}

function HelpList({ items }: { items: string[] }) {
  return (
    <ul className="help-list">
      {items.map((item) => (
        <li key={item}>{item}</li>
      ))}
    </ul>
  );
}

function HelpExample({ children }: { children: React.ReactNode }) {
  return (
    <div className="help-ex">
      <span className="help-ex-label">Пример</span>
      {children}
    </div>
  );
}
