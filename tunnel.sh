#!/bin/bash
# GBC Analytics Tunnel — starts cloudflared and auto-updates bot WEBAPP_URL
# Same pattern as SpeakFlow/tunnel.sh

ENV_FILE="/root/Arsen/.env"
COMPOSE_DIR="/root/Arsen"

echo "[tunnel] Starting cloudflared tunnel on port 3001..."

cloudflared tunnel --url http://localhost:3001 2>&1 | while read -r line; do
    url=$(echo "$line" | grep -oP 'https://[a-zA-Z0-9-]+\.trycloudflare\.com')
    if [ -n "$url" ]; then
        current=$(grep '^WEBAPP_URL=' "$ENV_FILE" | cut -d'=' -f2)

        if [ "$current" != "$url" ]; then
            echo "[tunnel] New URL: $url"

            sed -i "s|^WEBAPP_URL=.*|WEBAPP_URL=$url|" "$ENV_FILE"
            echo "[tunnel] .env updated"

            cd "$COMPOSE_DIR"
            docker compose up -d bot 2>&1 | sed 's/^/[tunnel] /'
            echo "[tunnel] Bot restarted with new WEBAPP_URL"
        fi
    fi
done
