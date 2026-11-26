#!/usr/bin/env bash
# Deploy AI Modules to a server over SSH: rsync sources → docker compose build/up → health check.
# Run from any directory of the repository on a developer machine (needs ssh + rsync).
#
#   deploy/ship.sh          update the code and restart the app (data volume is kept)
#   deploy/ship.sh setup    first install or nginx change: .env (with a random ADMIN_TOKEN), deploy,
#                           basic-auth users file, nginx site + proxy snippet, TLS certificate via certbot
#   deploy/ship.sh status   container state, health, last log lines
#   deploy/ship.sh logs     follow application logs
#
# Settings (environment variables, defaults below):
#   DEPLOY_HOST   ssh target                 DEPLOY_DIR    directory on the server
#   DEPLOY_DOMAIN public domain name          DEPLOY_PORT   local port of the app on the server
set -euo pipefail

HOST="${DEPLOY_HOST:-pepper@pepper.dabb.ru}"
DIR="${DEPLOY_DIR:-/var/www/ai-modules}"
DOMAIN="${DEPLOY_DOMAIN:-ai-modules.angelojack.xyz}"
PORT="${DEPLOY_PORT:-8010}"
NAME="ai-modules"

cd "$(dirname "$0")/.."

remote() { ssh -o BatchMode=yes "$HOST" "$@"; }

sync_code() {
  echo "→ код → $HOST:$DIR/app"
  remote "mkdir -p '$DIR/app'"
  rsync -az --delete --exclude-from=deploy/rsync-exclude ./ "$HOST:$DIR/app/"
}

make_env() {
  echo "→ .env (создаётся только при первом запуске)"
  remote "DIR='$DIR' PORT='$PORT' bash -s" <<'REMOTE'
set -euo pipefail
cd "$DIR/app"
if [ -f .env ]; then
  echo "  .env уже есть — не трогаю"
  exit 0
fi
cp .env.example .env
token=$(openssl rand -hex 24)
sed -i "s|^APP_PORT=.*|APP_PORT=127.0.0.1:$PORT|" .env
sed -i "s|^# ADMIN_TOKEN=.*|ADMIN_TOKEN=$token|" .env
sed -i "s|^PRACTICE_AI_CODE=.*|PRACTICE_AI_CODE=0|" .env
sed -i "s|^CORS_ORIGINS=.*|CORS_ORIGINS=|" .env
chmod 600 .env
echo "  ADMIN_TOKEN=$token   ← сохраните: нужен для банка задач, генерации тестов и ИИ-провайдеров"
REMOTE
}

basic_auth() {
  echo "→ базовая авторизация (файл паролей создаётся только при первом запуске)"
  remote "NAME='$NAME' bash -s" <<'REMOTE'
set -euo pipefail
file=/etc/nginx/$NAME.htpasswd
if sudo test -f "$file"; then
  echo "  $file уже есть — пароль не меняю"
  exit 0
fi
user=aimodules
pass=$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-16)
printf '%s:%s\n' "$user" "$(openssl passwd -apr1 "$pass")" | sudo tee "$file" >/dev/null
sudo chown root:www-data "$file"
sudo chmod 640 "$file"
echo "  логин: $user   пароль: $pass   ← сохраните"
REMOTE
}

nginx_site() {
  echo "→ nginx: сайт $DOMAIN → 127.0.0.1:$PORT"
  sed -e "s|__DOMAIN__|$DOMAIN|g" -e "s|__PORT__|$PORT|g" deploy/nginx-site.conf \
    | remote "sudo tee /etc/nginx/sites-available/$NAME >/dev/null"
  remote "sudo tee /etc/nginx/snippets/$NAME-proxy.conf >/dev/null" < deploy/nginx-proxy.conf
  # the server is shared: never leave a broken site enabled (it would break nginx reloads for everyone)
  remote "sudo ln -sfn /etc/nginx/sites-available/$NAME /etc/nginx/sites-enabled/$NAME
          if sudo nginx -t; then sudo systemctl reload nginx
          else sudo rm -f /etc/nginx/sites-enabled/$NAME; echo 'nginx -t не прошёл — сайт отключён' >&2; exit 1; fi"
  echo "→ TLS-сертификат (certbot; существующий сертификат переиспользуется)"
  remote "sudo certbot --nginx -d '$DOMAIN' --non-interactive --agree-tos --redirect --keep-until-expiring"
  remote "if sudo nginx -t; then sudo systemctl reload nginx
          else sudo rm -f /etc/nginx/sites-enabled/$NAME; sudo systemctl reload nginx; echo 'nginx -t не прошёл после certbot — сайт отключён' >&2; exit 1; fi"
}

deploy() {
  sync_code
  echo "→ сборка и запуск контейнера"
  remote "cd '$DIR/app' && docker compose -p '$NAME' up -d --build --remove-orphans"
  echo "→ проверка здоровья"
  remote "for i in \$(seq 1 90); do curl -fsS http://127.0.0.1:$PORT/api/health >/dev/null 2>&1 && exit 0; sleep 2; done; echo 'приложение не ответило за 3 минуты' >&2; exit 1"
  remote "curl -fsS http://127.0.0.1:$PORT/api/health" | head -c 300; echo
  echo "✓ готово: https://$DOMAIN"
}

case "${1:-deploy}" in
  setup)
    sync_code
    make_env
    deploy
    basic_auth
    nginx_site
    ;;
  deploy) deploy ;;
  status) remote "cd '$DIR/app' && docker compose -p '$NAME' ps && curl -fsS http://127.0.0.1:$PORT/api/health; echo; docker compose -p '$NAME' logs --tail 20" ;;
  logs) remote "cd '$DIR/app' && docker compose -p '$NAME' logs -f --tail 100" ;;
  *) echo "usage: $0 [setup|deploy|status|logs]" >&2; exit 2 ;;
esac
