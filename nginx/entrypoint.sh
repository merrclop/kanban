#!/bin/sh
set -eu

export DOMAIN="${DOMAIN:-localhost}"
export PRIMARY_DOMAIN="${DOMAIN%% *}"

CERT="/etc/letsencrypt/live/${PRIMARY_DOMAIN}/fullchain.pem"
KEY="/etc/letsencrypt/live/${PRIMARY_DOMAIN}/privkey.pem"

render_config() {
    if [ -f "$CERT" ] && [ -f "$KEY" ]; then
        echo "[nginx] SSL certificate found for ${PRIMARY_DOMAIN} — enabling HTTPS (80 -> 443)"
        envsubst '$DOMAIN $PRIMARY_DOMAIN' < /etc/nginx/templates-src/https.conf.template > /etc/nginx/conf.d/default.conf
    else
        echo "[nginx] No SSL certificate for ${PRIMARY_DOMAIN} — starting in HTTP mode (port 80)"
        envsubst '$DOMAIN $PRIMARY_DOMAIN' < /etc/nginx/templates-src/http.conf.template > /etc/nginx/conf.d/default.conf
    fi
}

render_config

# Кожні 6 годин перечитуємо конфіг і оновлені сертифікати без простою
(
    while :; do
        sleep 6h &
        wait $!
        render_config && nginx -s reload
    done
) &

exec nginx -g "daemon off;"
