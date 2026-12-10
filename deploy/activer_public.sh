#!/usr/bin/env bash
# Execute sur la VM : active le login, bascule le service sur public_app et ouvre le dashboard sur Internet.
set -euo pipefail

APP_DIR="$HOME/daily-briefing"
SERVICE=daily-briefing
cd "$APP_DIR"

echo "==> Dependances Python (aucune nouvelle normalement)"
.venv/bin/pip install -q -r requirements-dashboard.txt -r requirements.txt

if { [ ! -f data/users.json ] && [ ! -f data/auth.json ]; } || [ "${RESET_PASSWORD:-0}" = "1" ]; then
  echo "==> Mot de passe administrateur (12 caracteres minimum)"
  .venv/bin/python -m src.daily_briefing.auth set-password
fi

echo "==> Service : serveur protege par login"
sudo sed -i 's#src.daily_briefing.[a-z_]*:app#src.daily_briefing.public_app:app#' /etc/systemd/system/$SERVICE.service
sudo systemctl daemon-reload
sudo systemctl restart $SERVICE

echo "==> Verification"
for i in $(seq 1 20); do
  if curl -fs http://127.0.0.1:8765/api/health >/dev/null; then break; fi
  sleep 2
done
curl -fs http://127.0.0.1:8765/api/health >/dev/null || { echo "Le serveur ne repond pas : journalctl -u $SERVICE -n 50"; exit 1; }
CODE_API=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8765/api/campaigns)
CODE_HOME=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8765/)
echo "Sans login : /api/campaigns -> $CODE_API (attendu 401), page d'accueil -> $CODE_HOME (attendu 303)"
if [ "$CODE_API" != "401" ] || [ "$CODE_HOME" != "303" ]; then
  echo "ERREUR : le login n'est pas actif. Je ne publie RIEN sur Internet."
  exit 1
fi

echo "==> Ouverture sur Internet (Tailscale Funnel)"
echo "Si un lien login.tailscale.com/f/funnel apparait, ouvre-le, active Funnel, puis reviens ici."
sudo tailscale funnel --bg 8765
echo
sudo tailscale funnel status
echo
echo "Termine. Ouvre l'adresse https ci-dessus depuis n'importe quel appareil : la page de connexion doit s'afficher."
