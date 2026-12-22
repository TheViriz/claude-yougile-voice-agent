#!/usr/bin/env bash
set -euo pipefail
# Ubuntu Server 24.04 amd64. Run with sudo bash setup.sh.
if [[ $EUID != 0 ]]; then echo 'Запустите sudo bash setup.sh'; exit 1; fi
source /etc/os-release
if [[ $ID != ubuntu || $VERSION_ID != 24.04 || $(uname -m) != x86_64 || ! -d /run/systemd/system ]]; then
    echo 'Требуется Ubuntu 24.04 x86_64 с systemd.'
    exit 1
fi
dir=/opt/yougile-voice
unit=yougile-voice.service
repo=https://github.com/TheViriz/claude-yougile-voice-agent.git
rev=9c65232d03a64c7c66086a6bcd1198cf6ad85ec4
apt-get update
apt-get install -y git python3-venv libgomp1 ca-certificates nano
if ! id ygvoice >/dev/null 2>&1; then
    useradd --system --user-group --create-home --home-dir /var/lib/ygvoice --shell /usr/sbin/nologin ygvoice
fi
[[ $(getent passwd ygvoice | cut -d: -f6) == /var/lib/ygvoice ]] || exit 1
if [[ ! -d $dir ]]; then
    git clone --no-checkout "$repo" "$dir"
    git -C "$dir" checkout --detach "$rev"
fi
cd "$dir"
[[ $(git rev-parse HEAD) == "$rev" ]] || { echo 'В каталоге уже есть другая версия.'; exit 1; }
python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
.venv/bin/python -m pip check
asbot() { runuser -u ygvoice -- env HOME=/var/lib/ygvoice "$dir/.venv/bin/python" "$@"; }
asbot -m unittest -q
if [[ ! -f .env ]]; then install -m 640 -o root -g ygvoice .env.example .env; fi
chown root:ygvoice .env
chmod 640 .env
echo 'Заполните TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_IDS, YOUGILE_API_KEY и YOUGILE_COLUMN_ID. Сохраните Ctrl+O, Enter, Ctrl+X.'
nano .env
asbot - <<'PY'
from dotenv import dotenv_values
env = dotenv_values(".env", interpolate=False)
for key in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_IDS", "YOUGILE_API_KEY", "YOUGILE_COLUMN_ID"):
    if not env.get(key):
        raise SystemExit("Заполните " + key + " и повторите запуск установщика.")
if not all(x.strip().isdigit() for x in env["TELEGRAM_ALLOWED_IDS"].split(",")):
    raise SystemExit("Укажите числовые Telegram ID через запятую.")
PY
asbot bot.py check
asbot bot.py model
cat >/etc/systemd/system/yougile-voice.service <<'UNIT'
[Unit]
Description=YouGile Telegram voice assistant
Wants=network-online.target
After=network-online.target

[Service]
User=ygvoice
Group=ygvoice
WorkingDirectory=/opt/yougile-voice
Environment=HOME=/var/lib/ygvoice
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/opt/yougile-voice/.venv/bin/python -u bot.py
Restart=always
RestartSec=15
TimeoutStopSec=120
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/ygvoice
UMask=0077

[Install]
WantedBy=multi-user.target
UNIT
systemd-analyze verify "/etc/systemd/system/$unit"
systemctl daemon-reload
systemctl enable "$unit"
systemctl restart "$unit"
sleep 4
systemctl status --no-pager "$unit"
