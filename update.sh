#!/bin/sh
# Deploy the latest server on the home server: refresh docker-compose.yml
# from GitHub, pull the image and restart if anything changed. Settings
# stay in .env next to it. What's Up Docker also redeploys new images by
# itself; run this after changing .env or docker-compose.yml.
set -e
cd "$(dirname "$0")"
curl -fsSL https://raw.githubusercontent.com/amcarvalho/esp32-board/main/docker-compose.yml -o docker-compose.yml.new
mv docker-compose.yml.new docker-compose.yml
docker compose pull esp32-board
docker compose up -d
