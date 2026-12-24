#!/usr/bin/env bash
# Включает закрытый сервис со статистикой и рассылкой. Если порты 80 или 443 заняты, ничего не меняет.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Запусти от root"; exit 1; }
NAME=unikalizator-bot; ENV=/etc/$NAME.env; SRC=${BOT_FILES:-https://islamabdulkadirov23-code.github.io/unikalizator/bot}
[ -f $ENV ] || { echo "Бот на этом сервере не найден, ничего не менял"; exit 1; }
command -v apt-get >/dev/null || { echo "Нужен Ubuntu или Debian, ничего не менял"; exit 1; }
if ! grep -q '^PANEL_URL=' $ENV; then
  BUSY=$(ss -Hltnp '( sport = :80 or sport = :443 )')
  if [ -n "$BUSY" ] || [ -e /etc/caddy/Caddyfile ]; then
    echo "СТОП: веб-порты уже заняты, ничего не менял. Пришли этот текст:"; echo "${BUSY:-Caddy уже установлен}"; exit 1
  fi
  IP=$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')
  case $IP in ''|10.*|192.168.*|172.1[6-9].*|172.2?.*|172.3[01].*|100.*|127.*) echo "Не определил внешний адрес ($IP), ничего не менял"; exit 1;; esac
  HOST=${IP//./-}.sslip.io
  apt-get update -qq
  apt-cache show caddy >/dev/null 2>&1 || { echo "СТОП: в этой системе нет готового пакета caddy, ничего не менял. Пришли этот текст:"; . /etc/os-release; echo "$PRETTY_NAME"; exit 1; }
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq caddy >/dev/null
  printf '%s {\n\tencode gzip\n\trequest_body {\n\t\tmax_size 64KB\n\t}\n\treverse_proxy 127.0.0.1:8791\n}\n' "$HOST" > /etc/caddy/Caddyfile
  if command -v ufw >/dev/null && ufw status | grep -q '^Status: active'; then ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; fi
  systemctl enable -q caddy; systemctl restart caddy
  printf 'PANEL_URL=https://%s\nOWNER_CODE=%s\n' "$HOST" "$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')" >> $ENV
fi
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
for f in bot.py run.py install.sh; do curl -fsS "$SRC/$f" -o "$T/$f"; done
systemctl stop $NAME || true
rm -f /var/lib/$NAME/current.py   # старая копия кода бота, база bot.db остаётся
bash "$T/install.sh"
URL=$(sed -n 's/^PANEL_URL=//p' $ENV); CODE=$(sed -n 's/^OWNER_CODE=//p' $ENV)
echo "Жду защищённый адрес, до двух минут…"
for _ in $(seq 60); do
  if [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' "$URL/" || true)" = 404 ]; then
    echo; echo "СЕРВИС РАБОТАЕТ. Отправь своему боту эту строку, она закрепит сервис за тобой:"; echo; echo "/owner $CODE"; echo; exit 0
  fi
  sleep 2
done
echo "Сервис поставлен, но адрес $URL не отвечает. Пришли этот текст:"; journalctl -u caddy -n 8 --no-pager -o cat | cut -c1-400; exit 1
