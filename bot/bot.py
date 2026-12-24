#!/usr/bin/env python3
"""Бот: на /start присылает картинку и кнопки. Только стандартный Python, токен берётся из BOT_TOKEN."""
import hashlib, hmac, json, os, secrets, sqlite3, sys, threading, time, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = "https://islamabdulkadirov23-code.github.io/unikalizator/"
PHOTO = PAGE + "start.png"
TEXT = "Привет! Чем могу помочь?"
# Видно на пустом экране над кнопкой «Старт»
ABOUT = "Помогаю с рилсами. Нажми кнопку внизу, чтобы начать."
# Новая кнопка = новая строка в этом списке
PANEL = os.environ.get("PANEL_URL", "").rstrip("/")  # адрес сервиса, пусто = сервис выключен
APP = PAGE + (f"?s={PANEL.split('//')[-1]}" if PANEL else "")  # страница узнаёт отсюда, куда отмечаться
BUTTONS = [
    [{"text": "Уникализатор рилсов", "web_app": {"url": APP}}],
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


# ---------- кто пользуется ----------
HOME = Path(os.environ.get("STATE_DIRECTORY", "."))
PORT = int(os.environ.get("PANEL_PORT", 8791))
CLAIM = os.environ.get("OWNER_CODE", "")  # одноразовый код хозяина, его создаёт установщик
LOCK, ONLINE, LINKS = threading.RLock(), {}, {}
DB = None


def db(sql, *a):
    with LOCK, DB:
        return DB.execute(sql, a).fetchall()


def open_db():
    global DB
    DB = sqlite3.connect(HOME / "bot.db", check_same_thread=False)
    DB.executescript("""
        create table if not exists users(id integer primary key, since real, blocked int default 0, muted int default 0);
        create table if not exists events(at real, id int, kind text, n int);
        create index if not exists events_at on events(at);
        create table if not exists jobs(id integer primary key, key text unique, at real, text text, button text, url text,
            total int, last int default 0, ok int default 0, bad int default 0, done int default 0);
        create table if not exists conf(k text primary key, v text);
        create table if not exists sessions(h text primary key, until real);""")


def owner():
    r = db("select v from conf where k='owner'")
    return int(r[0][0]) if r else None


def seen(uid):
    db("insert into users(id,since) values(?,?) on conflict(id) do update set blocked=0", uid, time.time())


def sha(x):
    return hashlib.sha256(x.encode()).hexdigest()


def telegram_user(init):
    """Проверяет подпись Телеграма и возвращает человека, который открыл мини-ап."""
    d = dict(urllib.parse.parse_qsl(init, keep_blank_values=True))
    sign = d.pop("hash", "")
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    want = hmac.new(key, "\n".join(f"{k}={d[k]}" for k in sorted(d)).encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want.encode(), sign.encode()) or abs(time.time() - int(d["auth_date"])) > 86400:
        return None
    return json.loads(d["user"])


# ---------- рассылка ----------
def message(uid, text, button, url):
    p = {"reply_markup": {"inline_keyboard": [[{"text": button, "url": url}]]}} if button else {}
    call("sendMessage", chat_id=uid, text=text, **p)


def mailer():
    """Шлёт рассылки по очереди. После перезапуска продолжает с того же места, никому не шлёт дважды."""
    while True:
        try:
            job = db("select id,text,button,url,last from jobs where done=0 order by id limit 1")
            if not job:
                time.sleep(1)
                continue
            jid, text, button, url, last = job[0]
            nxt = db("select id from users where id>? and blocked=0 and muted=0 order by id limit 1", last)
            if not nxt:
                db("update jobs set done=1 where id=?", jid)
                continue
            uid = nxt[0][0]
            db("update jobs set last=? where id=?", uid, jid)
            ok = 0
            for _ in range(5):
                try:
                    message(uid, text, button, url)
                    ok = 1
                except ApiError as e:
                    if e.code == 429:
                        time.sleep(e.retry or 5)
                        continue
                    if e.code == 403:
                        db("update users set blocked=1 where id=?", uid)
                except (OSError, ValueError):
                    pass  # ответа нет: могло дойти, поэтому не повторяем
                break
            db("update jobs set ok=ok+?, bad=bad+? where id=?", ok, 1 - ok, jid)
            time.sleep(.05)
        except Exception as e:
            print("Рассылка:", repr(e), flush=True)
            time.sleep(5)


# ---------- сервис ----------
def stats(tz):
    now = time.time()
    day = (now - tz * 60) // 86400 * 86400 + tz * 60
    one = lambda q, *a: db(q, *a)[0][0] or 0
    with LOCK:
        live = [w for t, w in ONLINE.values() if now - t < 75]
    opened = lambda a, b=now + 1: one("select count(distinct id) from events where kind='open' and at>=? and at<?", a, b)
    return {
        "now": len(live), "working": sum(live), "users": one("select count(*) from users where blocked=0"),
        "blocked": one("select count(*) from users where blocked=1"),
        "reach": one("select count(*) from users where blocked=0 and muted=0"),
        "new1": one("select count(*) from users where since>=?", day), "new7": one("select count(*) from users where since>=?", day - 6 * 86400),
        "open1": opened(day), "open7": opened(day - 6 * 86400),
        "made1": one("select sum(n) from events where kind='made' and at>=?", day), "made": one("select sum(n) from events where kind='made'"),
        "days": [opened(day - i * 86400, day - (i - 1) * 86400) for i in range(13, -1, -1)],
        "jobs": [dict(zip(("text", "total", "ok", "bad", "done"), r)) for r in
                 db("select text,total,ok,bad,done from jobs order by id desc limit 10")],
    }


LOGIN = """<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta name="robots" content="noindex"><title>Вход</title>
<style nonce="NONCE">:root{color-scheme:light dark}body{font:16px system-ui;padding:32px}</style><body><p id="p">Вхожу…</p><script nonce="NONCE">
fetch('/in',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({t:location.hash.slice(1)})})
.then(r=>{if(r.ok)location.replace('/');else p.textContent='Ссылка уже не действует. Попроси у бота новую.'}).catch(()=>{p.textContent='Нет связи.'})</script>"""
HTML = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Панель</title><style nonce="NONCE">
:root{color-scheme:light dark;--bg:#F4F5F8;--ink:#0B0D12;--ink2:rgb(11 13 18/.62);--card:#fff;--line:rgb(11 13 18/.1);--blue:#005EEF;--fill:#0A6BFF;--soft:rgb(0 94 239/.12);--err:#D92D20;--ok:#15803D}
@media(prefers-color-scheme:dark){:root{--bg:#050505;--ink:#fff;--ink2:rgb(250 250 250/.6);--card:#111;--line:rgb(255 255 255/.12);--blue:#3B8CFF;--soft:rgb(59 140 255/.18);--err:#FF6B6B;--ok:#4ADE80}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:400 15px/22px Geist,-apple-system,system-ui,Inter,sans-serif}
main{max-width:720px;margin:auto;padding:32px 16px 48px;display:grid;gap:16px}h1{font-size:26px;line-height:32px;margin:0;font-weight:600}h2{font-size:17px;margin:0 0 12px;font-weight:600}
.card{background:var(--card);border:1px solid var(--line);border-radius:24px;padding:20px;min-width:0}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.n{font-size:34px;line-height:40px;font-weight:600;font-variant-numeric:tabular-nums}.s{color:var(--ink2);font-size:13px;line-height:18px}.live .n{color:var(--blue)}
.row{display:flex;justify-content:space-between;gap:12px;padding:8px 0;border-top:1px solid var(--line)}.row:first-of-type{border:0}.row b{font-weight:600;font-variant-numeric:tabular-nums;white-space:nowrap}
#bars{display:flex;align-items:flex-end;gap:4px;height:90px}#bars div{flex:1;background:var(--fill);border-radius:4px 4px 0 0;min-height:2px}.ax{display:flex;justify-content:space-between;margin-top:6px}
label{display:block;font-size:13px;font-weight:500;margin:0 0 6px}textarea,input{width:100%;font:inherit;font-size:16px;color:inherit;background:var(--bg);border:1px solid var(--line);border-radius:16px;padding:12px 14px;margin-bottom:12px}textarea{min-height:130px;resize:vertical}
button{font:500 15px/20px inherit;font-family:inherit;border:0;border-radius:99px;padding:13px 20px;background:var(--fill);color:#fff;cursor:pointer}button.q{background:var(--soft);color:var(--blue)}button:disabled{opacity:.45;cursor:default}.btns{display:flex;flex-wrap:wrap;gap:8px}
:focus-visible{outline:2px solid var(--blue);outline-offset:2px}#msg{margin-top:12px;overflow-wrap:anywhere}#msg.e{color:var(--err)}#msg.k{color:var(--ok)}.j{white-space:pre-wrap;overflow-wrap:anywhere;min-width:0}
dialog{border:1px solid var(--line);border-radius:24px;background:var(--card);color:inherit;padding:24px;max-width:min(400px,calc(100vw - 32px))}dialog::backdrop{background:rgb(0 0 0/.5)}dialog p{margin:0 0 16px}
</style></head><body><main><h1>Уникализатор</h1>
<div class="grid"><div class="card live"><div class="n" id="now">–</div><div class="s">сейчас в уникализаторе</div></div><div class="card"><div class="n" id="users">–</div><div class="s">людей в боте</div></div></div>
<section class="card"><h2>Подробнее</h2><div id="rows"></div></section>
<section class="card"><h2>Открывали уникализатор за 14 дней</h2><div id="bars" role="img" aria-label="Людей в день за 14 дней"></div><div class="ax s"><span id="d0"></span><span>сегодня</span></div></section>
<section class="card"><h2>Рассылка</h2><label for="t">Текст</label><textarea id="t" maxlength="4000"></textarea><label for="bt">Кнопка, если нужна</label><input id="bt" maxlength="60" placeholder="Например: Смотреть рилс"><label for="bu">Ссылка кнопки</label><input id="bu" type="url" maxlength="500" placeholder="https://">
<div class="btns"><button class="q" id="test">Прислать только мне</button><button id="send">Отправить всем</button></div><div id="msg" role="status"></div></section>
<section class="card"><h2>Прошлые рассылки</h2><div id="jobs"></div></section>
<div class="btns"><button class="q" id="out">Выйти на всех устройствах</button></div></main>
<dialog id="dlg"><p id="ask"></p><div class="btns"><button id="yes">Отправить</button><button class="q" id="no">Отмена</button></div></dialog>
<script nonce="NONCE">
const $=i=>document.getElementById(i),f=n=>n.toLocaleString('ru');let S={},key=crypto.randomUUID();
const api=async(p,b)=>{const r=await fetch(p,b?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)}:{});if(r.status==404)return location.reload();const j=await r.json();if(!r.ok)throw Error(j.error);return j};
const say=(t,c)=>{$('msg').textContent=t;$('msg').className=c};
const row=(a,b)=>{const d=document.createElement('div');d.className='row';const x=document.createElement('span'),y=document.createElement('b');x.className='j';x.textContent=a;y.textContent=b;d.append(x,y);return d};
async function load(){try{S=await api('/api/stats?tz='+new Date().getTimezoneOffset());if(!S)return;$('now').textContent=f(S.now);$('users').textContent=f(S.users);
$('rows').replaceChildren(...[['Обрабатывают видео прямо сейчас',S.working],['Новых в боте сегодня',S.new1],['Новых за 7 дней',S.new7],['Открывали уникализатор сегодня',S.open1],['Открывали за 7 дней',S.open7],['Сделано версий сегодня',S.made1],['Сделано версий всего',S.made],['Получат рассылку',S.reach],['Заблокировали бота',S.blocked]].map(([a,b])=>row(a,f(b))));
const m=Math.max(1,...S.days);$('bars').replaceChildren(...S.days.map(v=>{const d=document.createElement('div');d.style.height=v/m*100+'%';d.title=v;return d}));$('d0').textContent=new Date(Date.now()-13*864e5).toLocaleDateString('ru',{day:'numeric',month:'long'});
$('jobs').replaceChildren(...(S.jobs.length?S.jobs.map(j=>row(j.text.slice(0,120),j.done?`дошло ${f(j.ok)} из ${f(j.ok+j.bad)}`:`идёт: ${f(j.ok+j.bad)} из ${f(j.total)}`)):[row('Пока не было','')]))}catch(e){}}
const data=()=>({text:$('t').value,button:$('bt').value,url:$('bu').value});
$('test').onclick=async()=>{$('test').disabled=true;try{await api('/api/test',data());say('Отправил тебе в бот, проверь, как выглядит.','k')}catch(e){say(e.message||'Нет связи','e')}$('test').disabled=false};
$('send').onclick=()=>{if(!$('t').value.trim())return say('Напиши текст.','e');$('ask').textContent=`Отправить это сообщение всем? Получат: ${f(S.reach||0)}. Отменить будет нельзя.`;$('dlg').showModal()};
$('no').onclick=()=>$('dlg').close();
$('yes').onclick=async()=>{$('dlg').close();$('send').disabled=true;try{await api('/api/send',{...data(),key});key=crypto.randomUUID();$('t').value=$('bt').value=$('bu').value='';say('Рассылка пошла. Ход виден ниже.','k');load()}catch(e){say(e.message||'Нет связи. Проверь список ниже, прежде чем повторять.','e')}$('send').disabled=false};
$('out').onclick=async()=>{await api('/api/out',{});location.reload()};load();setInterval(()=>document.hidden||load(),5000);
</script></body></html>
"""


class Web(BaseHTTPRequestHandler):
    timeout = 15
    server_version, sys_version = "web", ""

    def log_message(self, *a):
        pass

    def reply(self, code, body, kind="application/json", **head):
        nonce = secrets.token_urlsafe(16)
        if kind == "text/html":
            body = body.replace("NONCE", nonce)
        body = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
        self.send_response(code)
        for k, v in {"Content-Type": kind + "; charset=utf-8", "Content-Length": len(body), "Cache-Control": "no-store",
                     "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY",
                     "Content-Security-Policy": f"default-src 'none';script-src 'nonce-{nonce}';style-src 'nonce-{nonce}';"
                     "connect-src 'self';base-uri 'none';form-action 'none';frame-ancestors 'none'", **head}.items():
            self.send_header(k.replace("_", "-"), str(v))
        self.end_headers()
        self.wfile.write(body)

    def no(self):
        self.reply(404, "Нет доступа", "text/plain")

    def mine(self):
        """Пускает только хозяина: нужен ключ, который выдаётся по ссылке из его Телеграма."""
        for c in self.headers.get("Cookie", "").split(";"):
            k, _, v = c.strip().partition("=")
            if k == "__Host-s" and v and db("select 1 from sessions where h=? and until>?", sha(v), time.time()):
                return True
        return False

    def do_GET(self):
        path, _, q = self.path.partition("?")
        if path == "/in":
            return self.reply(200, LOGIN, "text/html")
        if not self.mine():
            return self.no()
        if path == "/":
            return self.reply(200, HTML, "text/html")
        if path == "/api/stats":
            try:
                tz = max(-840, min(840, int(urllib.parse.parse_qs(q).get("tz", ["0"])[0])))
            except ValueError:
                tz = 0
            return self.reply(200, stats(tz))
        self.no()

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 <= n <= 40000:
                return self.no()
            d = json.loads(self.rfile.read(n))
            if not isinstance(d, dict):
                return self.no()
            if self.path == "/ping":
                return self.ping(d)
            if self.headers.get("Origin") != PANEL:  # запрос с чужого сайта
                return self.no()
            if self.path == "/in":
                with LOCK:
                    until = LINKS.pop(sha(str(d.get("t"))), 0)
                if until < time.time():
                    return self.no()
                s = secrets.token_urlsafe(32)
                db("delete from sessions where until<?", time.time())
                db("insert into sessions values(?,?)", sha(s), time.time() + 30 * 86400)
                return self.reply(200, {}, Set_Cookie=f"__Host-s={s}; Path=/; Max-Age=2592000; Secure; HttpOnly; SameSite=Lax")
            if not self.mine():
                return self.no()
            if self.path == "/api/out":
                db("delete from sessions")
                return self.reply(200, {})
            if self.path in ("/api/test", "/api/send"):
                return self.post(d)
            self.no()
        except (ValueError, KeyError, TypeError):
            self.no()

    def ping(self, d):
        u = telegram_user(str(d.get("init", "")))
        if not u:
            return self.no()
        uid, now, kind = int(u["id"]), time.time(), d.get("kind")
        with LOCK:
            fresh = now - ONLINE.get(uid, (0, 0))[0] > 75
            ONLINE[uid] = (now, 1 if d.get("busy") else 0)
            for k in [k for k, (t, _) in ONLINE.items() if now - t > 600]:
                del ONLINE[k]
        if u.get("allows_write_to_pm"):
            db("insert or ignore into users(id,since) values(?,?)", uid, now)
        if fresh:
            db("insert into events values(?,?,'open',1)", now, uid)
        if kind == "made" and d.get("n") in (1, 3, 5) and \
                db("select count(*) from events where kind='made' and id=? and at>?", uid, now - 60)[0][0] < 10:
            db("insert into events values(?,?,'made',?)", now, uid, d["n"])
        self.reply(200, {})

    def post(self, d):
        text, button, url = (str(d.get(k) or "").strip() for k in ("text", "button", "url"))
        err = "Напиши текст." if not text else "Текст длиннее 4000 знаков." if len(text) > 4000 else \
            "Для кнопки нужны и название, и ссылка." if bool(button) != bool(url) else \
            "Ссылка должна начинаться с https://" if url and not url.startswith("https://") else ""
        if err:
            return self.reply(400, {"error": err})
        if self.path == "/api/test":
            try:
                message(owner(), text, button, url)
            except ApiError as e:
                return self.reply(400, {"error": f"Телеграм не принял сообщение: {e}"})
            except OSError:
                return self.reply(400, {"error": "Нет связи с Телеграмом."})
            return self.reply(200, {})
        total = db("select count(*) from users where blocked=0 and muted=0")[0][0]
        db("insert or ignore into jobs(key,at,text,button,url,total) values(?,?,?,?,?,?)", str(d["key"])[:64], time.time(), text, button, url, total)
        self.reply(200, {})


def web():
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), Web).serve_forever()  # наружу не смотрит, только через Caddy
    except OSError as e:
        print("Сервис не запустился:", e, flush=True)


def answer(update):
    member = update.get("my_chat_member")
    if member and member["chat"].get("type") == "private":
        if member["new_chat_member"]["status"] == "kicked":
            db("update users set blocked=1 where id=?", member["chat"]["id"])
        return
    m = update.get("message") or {}
    chat, words = m.get("chat") or {}, (m.get("text") or "").split()
    if chat.get("type") != "private":
        return
    uid = chat["id"]
    seen(uid)
    cmd = words[0].split("@")[0] if words else ""
    if cmd == "/owner" and CLAIM and len(words) == 2 and owner() is None and hmac.compare_digest(words[1].encode(), CLAIM.encode()):
        db("insert into conf values('owner',?)", str(uid))
        call("sendMessage", chat_id=uid, text="Готово, сервис теперь твой. Чтобы войти, отправь /panel")
        return
    if cmd == "/panel" and PANEL and uid == owner():
        t = secrets.token_urlsafe(32)
        with LOCK:
            LINKS.clear()
            LINKS[sha(t)] = time.time() + 300
        call("sendMessage", chat_id=uid, text="Вход в сервис. Ссылка работает один раз и 5 минут. Никому её не пересылай.",
             link_preview_options={"is_disabled": True}, reply_markup={"inline_keyboard": [[{"text": "Открыть сервис", "url": f"{PANEL}/in#{t}"}]]})
        return
    if cmd == "/stop":
        db("update users set muted=1 where id=?", uid)
        call("sendMessage", chat_id=uid, text="Больше не буду присылать рассылки. Вернуть их: /start")
        return
    if cmd != "/start":
        return
    db("update users set muted=0 where id=?", uid)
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
    open_db()
    threading.Thread(target=mailer, daemon=True).start()
    if PANEL:
        threading.Thread(target=web, daemon=True).start()
    offset, ready = 0, False
    while True:
        try:
            if not ready:
                call("setChatMenuButton", menu_button={"type": "web_app", "text": "Уникализатор", "web_app": {"url": APP}})
                call("setMyCommands", commands=[{"command": "start", "description": "Открыть меню"}, {"command": "stop", "description": "Не получать рассылки"}])
                call("setMyDescription", description=ABOUT)
                ready = True
                print("Бот запущен", flush=True)
            for u in call("getUpdates", wait=65, offset=offset, timeout=50, allowed_updates=["message", "my_chat_member"]):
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
