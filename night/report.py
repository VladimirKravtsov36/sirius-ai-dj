"""Rebuild report from a validated, monotonic snapshot."""
import json,sys,statistics
from pathlib import Path
from metrics import clean
from plan import jobs
from ablations import paired_report

dst=Path('night/report')
dst.mkdir(exist_ok=True)
data=dst/'progress.json'
rows=clean(json.loads(Path(sys.argv[1]).read_text()))
if data.exists():
    prev=json.loads(data.read_text())
    if not {r['id'] for r in prev if r['ok']} <= {r['id'] for r in rows if r['ok']}:
        raise ValueError('incomplete snapshot')
data.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
good=[r for r in rows if r['ok']]
lines=['# Ночной прогон · 21 декабря 2026','','[Вызовы функций и параметры всех 1 688 вариантов](../recipes/README.md)','',
       f'Обработано {len(rows)} из {len(jobs)}. Успешно {len(good)}. Ошибок {len(rows)-len(good)}.','',
       'RTX 4090 D · ACE-Step 1.5 Turbo · 8 шагов (серия 7 — от 4 до 20, серия 13 сокращает расписание) · Demucs 4.1.0. Время в таблице включает сведение, без загрузки модели и подготовки исходников. Память по пику выделений PyTorch основного процесса.','',
       '| Серия | Готово | План | Ошибок | Медиана, с | Пик, ГБ |','|---|---:|---:|---:|---:|---:|']
for k in (1,3,4,2,5,6,9,7,10,11,12,13,14):
    batch=[r for r in rows if r['group']==k]
    ok=[r for r in batch if r['ok']]
    n=sum(j['group']==k for j in jobs)
    med=round(statistics.median(r['wall'] for r in ok),1) if ok else '—'
    peak=max((r['peakGB'] for r in ok),default='—')
    lines.append(f'| {k} | {len(ok)} | {n} | {len(batch)-len(ok)} | {med} | {peak} |')
lines+=['','Ошибки: '+(', '.join(r['id'] for r in rows if not r['ok']) or 'нет'),
        '',f"Проверено совпадение PCM вне правки до кодирования в MP3 у {sum(bool(r.get('pcm')) for r in good)} вариантов.",
        '', 'Параметры, длительность, хеш MP3, RMS, разница с оригиналом и число тихих секунд доступны в [progress.json](progress.json). Это технические измерения. Музыкальную оценку заполняют слушатели.']
lines+=['','## 7. Шаги × audio_cover_strength','',
        'Две пары, seed 42, по 15 комбинаций. Фактические шаги измерены по вызовам декодера. Выше 8 шагов — экспериментальный режим Turbo.',
        '','| Вариант | Strength | Задано | Выполнено | Генерация, с | Всего, с |','|---|---:|---:|---:|---:|---:|']
for r in good:
    if r['group']==7:
        lines.append('| '+' | '.join(str(r[k]) for k in ('id','strength','steps','actual_steps','seconds','wall'))+' |')
lines+=paired_report(good)
lines+=['','## Сравнение версий' ,'',
        'CLAP — близость к тексту. В сериях 10–13 текст и образец оценки фиксированы по целевому стилю независимо от подсказки для генерации. MERT — сходство с исходником и референсом по фрагментам. Ритм — корреляция изменений спектра с исходником. Значения не являются оценкой слушателей. Сравнивайте версии одного трека с одинаковой задачей.',
        '','| Вариант | CLAP | MERT исходник | MERT образец | Ритм |','|---|---:|---:|---:|---:|']
for r in good:
    if 'clap' in r:
        lines.append('| '+' | '.join(str(r.get(k,'—')) for k in ('id','clap','source','reference','pulse'))+' |')
(dst/'README.md').write_text('\n'.join(lines)+'\n')
