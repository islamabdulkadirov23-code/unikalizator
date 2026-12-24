#!/usr/bin/env bash
# Ставит бота отдельной службой. Другие сервисы на сервере не трогает, порты не открывает.
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Запусти через sudo"; exit 1; }
command -v python3 >/dev/null || { echo "На сервере нет python3"; exit 1; }
command -v systemctl >/dev/null || { echo "На сервере нет systemd"; exit 1; }
NAME=unikalizator-bot
if [ -f /etc/$NAME.env ]; then echo "Токен уже сохранён, обновляю только код"; else
  while :; do
    echo
    echo "Сейчас открой Телеграм, @BotFather, и скопируй токен бота."
    read -rsp "Потом вернись сюда, вставь его и нажми Enter (он не будет виден): " BOT_TOKEN || exit 1
    echo
    BOT_TOKEN=$(printf '%s' "$BOT_TOKEN" | tr -d '[:space:]')
    if ! [[ $BOT_TOKEN =~ ^[0-9]{6,}:[A-Za-z0-9_-]{30,}$ ]]; then
      echo "Это не токен: вставилось что-то другое. Скопируй токен ещё раз."
      continue
    fi
    export BOT_TOKEN
    if WHO=$(python3 bot.py --check); then break; fi
    echo "Попробуй ещё раз или нажми Ctrl+C, чтобы выйти."
  done
  echo "Токен подходит: $WHO"
  (umask 077; printf 'BOT_TOKEN=%s\n' "$BOT_TOKEN" > /etc/$NAME.env)
fi
install -D -m 644 bot.py /opt/$NAME/bot.py
install -D -m 644 run.py /opt/$NAME/run.py
cat > /etc/systemd/system/$NAME.service <<UNIT
[Unit]
Description=Telegram bot: unikalizator
After=network-online.target
Wants=network-online.target
[Service]
EnvironmentFile=/etc/$NAME.env
ExecStart=/usr/bin/env python3 /opt/$NAME/run.py
StateDirectory=$NAME
NoNewPrivileges=yes
Restart=always
RestartSec=5
DynamicUser=yes
ProtectHome=yes
MemoryMax=100M
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable -q $NAME
systemctl restart $NAME
sleep 8
systemctl is-active -q $NAME && journalctl -u $NAME -n 4 --no-pager -o cat && echo "Готово: отправь боту /start"
