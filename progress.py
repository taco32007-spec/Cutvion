"""Report active Cutvion work in a Codespaces integrated terminal."""
import fcntl
import json
from pathlib import Path
import time
from urllib.request import build_opener, ProxyHandler

STAGES = {
    'queue':'Очередь', 'importing':'Загрузка', 'probe':'Проверка видео',
    'speech':'Распознавание речи', 'analysis':'Анализ сцен',
    'background':'Подготовка фона', 'render':'Монтаж',
}


def status(jobs):
    active = [job for job in jobs if job.get('stage') in STAGES]
    if not active:
        return None
    job = next((j for j in active if j['stage'] != 'queue'), active[0])
    line = f"{STAGES[job['stage']]} · {int(job['progress'])}%"
    if job.get('parts'):
        line += f" · готово {len(job['clips'])} из {int(job['parts'])}"
    if len(active)>1:
        line += f" · заданий {len(active)}"
    return line


def monitor():
    # Keep one reporter per Codespace. Never send titles, URLs or captions to the terminal.
    opener = build_opener(ProxyHandler({}))
    print('Cutvion · отчёты включены. В ожидании заданий вывод приостановлен.', flush=True)
    previous = None
    reported = 0
    while True:
        try:
            with opener.open('http://127.0.0.1:8501/jobs', timeout=5) as response:
                line = status(json.load(response))
        except (OSError, ValueError, KeyError, TypeError):
            line = None
        now = time.monotonic()
        if line and (line != previous or now-reported >= 120):
            print(time.strftime('%H:%M:%S'), line, flush=True)
            reported = now
        elif previous and not line:
            print('Cutvion · активных заданий не видно. Отчёты приостановлены.', flush=True)
        previous = line
        time.sleep(20)


if __name__ == '__main__':
    with (Path.home()/'.cutvion-progress.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('Cutvion · отчёты уже включены.')
        else:
            try:
                monitor()
            except KeyboardInterrupt:
                pass
