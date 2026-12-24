#!/usr/bin/env python3
"""Бот: на /start присылает картинку и кнопки. Только стандартный Python, токен берётся из BOT_TOKEN."""
import json, os, sys, time, urllib.error, urllib.request

PAGE = "https://islamabdulkadirov23-code.github.io/unikalizator/"
PHOTO = PAGE + "start.png"
TEXT = "Привет! Чем могу помочь?"
# Видно на пустом экране над кнопкой «Старт»
ABOUT = "Помогаю с рилсами. Нажми кнопку внизу, чтобы начать."
# Новая кнопка = новая строка в этом списке
BUTTONS = [
    [{"text": "Уникализатор рилсов", "web_app": {"url": PAGE}}],
]

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
API = os.environ.get("BOT_API", "https://api.telegram.org")


class ApiError(Exception):
    def __init__(self, code, text, retry=0):
        super().__init__(f"{code}: {text}")
        self.code, self.retry = code, retry


def call(method, wait=20, **params):
    req = urllib.request.Request(f"{API}/bot{TOKEN}/{method}", json.dumps(params).encode(),
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=wait) as r:
            return json.load(r)["result"]
    except urllib.error.HTTPError as e:
        try:
            d = json.load(e)
        except ValueError:
            d = {}
        raise ApiError(e.code, d.get("description", ""), d.get("parameters", {}).get("retry_after", 0)) from None


def answer(update):
    m = update.get("message") or {}
    chat, words = m.get("chat") or {}, (m.get("text") or "").split()
    if chat.get("type") != "private" or not words or words[0].split("@")[0] != "/start":
        return
    keys = {"inline_keyboard": BUTTONS}
    try:
        call("sendPhoto", chat_id=chat["id"], photo=PHOTO, caption=TEXT, reply_markup=keys)
    except ApiError as e:
        if e.code != 400:
            raise
        call("sendMessage", chat_id=chat["id"], text=TEXT, reply_markup=keys)  # картинка не загрузилась


def main():
    if not TOKEN:
        sys.exit("Нет BOT_TOKEN")
    if "--check" in sys.argv:
        try:
            me, hook = call("getMe"), call("getWebhookInfo")
        except ApiError as e:
            sys.exit("Телеграм не принял токен" if e.code in (401, 404) else f"Ошибка Телеграма {e}")
        if hook.get("url"):
            sys.exit("Бот уже подключён к другому сервису. Сначала отключи его там.")
        print("@" + me["username"])
        return
    offset, ready = 0, False
    while True:
        try:
            if not ready:
                call("setChatMenuButton", menu_button={"type": "web_app", "text": "Уникализатор", "web_app": {"url": PAGE}})
                call("setMyCommands", commands=[{"command": "start", "description": "Открыть меню"}])
                call("setMyDescription", description=ABOUT)
                ready = True
                print("Бот запущен", flush=True)
            for u in call("getUpdates", wait=65, offset=offset, timeout=50, allowed_updates=["message"]):
                offset = u["update_id"] + 1
                try:
                    answer(u)
                except ApiError as e:  # например, человек заблокировал бота
                    print("Не ответил:", e, flush=True)
                    time.sleep(e.retry)
                except (KeyError, TypeError, AttributeError) as e:
                    print("Ошибка в ответе:", repr(e), flush=True)
        except ApiError as e:
            print("Ошибка Телеграма", e, flush=True)
            time.sleep(max(e.retry, 5))
        except (OSError, ValueError) as e:
            print("Нет связи:", type(e).__name__, flush=True)
            time.sleep(5)


main()
