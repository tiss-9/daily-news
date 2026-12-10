#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$HOME/daily-briefing"
SERVICE=daily-briefing
cd "$APP_DIR"

echo "==> Fuseau horaire Europe/Paris"
sudo timedatectl set-timezone Europe/Paris

echo "==> Paquets systeme"
sudo apt-get update -y
sudo apt-get install -y python3-venv python3-pip

echo "==> Swap de 2 Go si peu de RAM"
if [ "$(free -m | awk '/^Mem:/{print $2}')" -lt 2000 ] && ! swapon --show | grep -q /swapfile; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null
  sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "==> Environnement Python"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -q -r requirements-dashboard.txt -r requirements.txt

mkdir -p data/logs
[ -f .env ] && chmod 600 .env

echo "==> Service systemd"
sudo tee /etc/systemd/system/$SERVICE.service >/dev/null <<UNIT
[Unit]
Description=The Daily Briefing
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$APP_DIR
Environment=TZ=Europe/Paris
Environment=PYTHONUNBUFFERED=1
ExecStart=$APP_DIR/.venv/bin/python -m uvicorn src.daily_briefing.server:app --host 127.0.0.1 --port 8765 --workers 1
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable $SERVICE >/dev/null
sudo systemctl restart $SERVICE

echo "==> Verification"
for i in $(seq 1 20); do
  if curl -fs http://127.0.0.1:8765/api/health >/dev/null; then echo "Serveur OK"; break; fi
  sleep 2
done
curl -fs http://127.0.0.1:8765/api/health || { echo "Le serveur ne repond pas : journalctl -u $SERVICE -n 50"; exit 1; }
echo

echo "==> Tailscale"
command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | sh
if ! tailscale status >/dev/null 2>&1; then
  echo "Ouvre le lien affiche ci-dessous pour connecter la VM a ton compte Tailscale :"
  sudo tailscale up --hostname daily-briefing
fi
sudo tailscale serve --bg 8765 >/dev/null

echo
echo "C'est en ligne. Dashboard (depuis un appareil connecte a Tailscale) :"
sudo tailscale serve status | grep -o 'https://[^ ]*' | head -1