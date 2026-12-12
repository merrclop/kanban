#!/usr/bin/env bash
set -euo pipefail

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

DOMAIN="${DOMAIN:-kanban.crm-ads-sync-saas.dev}"
EMAIL="${LETSENCRYPT_EMAIL:-}"
STAGING="${STAGING:-0}"

mkdir -p ./certbot/conf

EMAIL_ARG=(--register-unsafely-without-email)
if [ -n "$EMAIL" ]; then
  EMAIL_ARG=(--email "$EMAIL")
fi

STAGING_ARG=()
if [ "$STAGING" != "0" ]; then
  STAGING_ARG=(--staging)
fi

echo "### Отримання / оновлення сертифіката Let's Encrypt через DNS-01 для $DOMAIN"
echo "### Підказка для Name.com: коли Certbot покаже TXT-запис _acme-challenge.$DOMAIN,"
echo "### у полі Host введіть лише частину до основного домену (наприклад: _acme-challenge.kanban),"
echo "### зачекайте ~30–60 сек і натисніть Enter."
echo

docker compose --profile certbot run --rm certbot certonly \
  --manual \
  --preferred-challenges dns \
  "${STAGING_ARG[@]}" \
  "${EMAIL_ARG[@]}" \
  -d "$DOMAIN" \
  --agree-tos

echo
echo "### Запуск / перезавантаження стеку kanban + nginx на порту 8090..."
docker compose up -d --build
docker compose exec nginx nginx -s reload 2>/dev/null || true

echo "Готово! Перевірте: https://$DOMAIN:8090/health"
