#!/usr/bin/env python3
"""Держит бота запущенным и раз в минуту ставит новую версию bot.py с GitHub.
Работает без прав администратора. Если новая версия падает, возвращает прежнюю."""
import os, shutil, subprocess, sys, time, urllib.request
from pathlib import Path

SOURCE = os.environ.get("BOT_SOURCE", "https://islamabdulkadirov23-code.github.io/unikalizator/bot/bot.py")
EVERY = float(os.environ.get("BOT_EVERY", 60))   # как часто проверять обновления
PROBATION = float(os.environ.get("BOT_PROBATION", 60))  # сколько новая версия должна прожить
HOME = Path(os.environ.get("STATE_DIRECTORY", "."))
CURRENT, PREVIOUS, NEXT, BAD = (HOME / n for n in ("current.py", "previous.py", "next.py", "bad.py"))


def log(*a):
    print(*a, flush=True)


def start():
    return subprocess.Popen([sys.executable, str(CURRENT)]), time.monotonic()


def stop(child):
    child.terminate()
    try:
        child.wait(10)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def fetch():
    """Новая проверенная версия или None."""
    try:
        with urllib.request.urlopen(f"{SOURCE}?t={int(time.time())}", timeout=20) as r:
            code = r.read(1_000_000)
    except OSError:
        return None
    if code == CURRENT.read_bytes() or (BAD.exists() and code == BAD.read_bytes()):
        return None
    NEXT.write_bytes(code)
    try:
        ok = subprocess.run([sys.executable, str(NEXT), "--check"], capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None
    if ok.returncode or not ok.stdout.startswith(b"@"):
        # Телеграм мог быть недоступен, поэтому «плохой» считаем только версию с ошибкой в коде
        if b"Traceback" in ok.stderr or b"SyntaxError" in ok.stderr or not ok.stderr:
            NEXT.replace(BAD)
        log("Новая версия не прошла проверку, работает прежняя")
        return None
    return NEXT


def main():
    if not CURRENT.exists():
        shutil.copyfile(Path(__file__).with_name("bot.py"), CURRENT)
    (child, since), checked, fresh = start(), 0.0, False
    while True:
        time.sleep(1)
        now = time.monotonic()
        if child.poll() is not None:
            if fresh and PREVIOUS.exists():
                CURRENT.replace(BAD)
                PREVIOUS.replace(CURRENT)
                log("Новая версия упала, вернул прежнюю")
                fresh = False
            else:
                time.sleep(5)
            child, since = start()
            continue
        if fresh and now - since > PROBATION:
            fresh = False
            log("Новая версия работает")
        if not fresh and now - checked >= EVERY:
            checked = now
            if fetch():
                stop(child)
                CURRENT.replace(PREVIOUS)
                NEXT.replace(CURRENT)
                log("Ставлю новую версию")
                (child, since), fresh = start(), True


main()
