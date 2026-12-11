#!/usr/bin/env bash
# Pakai: scripts/healthcheck.sh [url] [jumlah-percobaan]

set -euo pipefail

url="${1:-http://127.0.0.1:8080/health}"
tries="${2:-10}"

for ((i = 1; i <= tries; i++)); do
    if curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then
        echo "OK: $url (percobaan $i)"
        exit 0
    fi

    echo "belum siap, percobaan $i/$tries" >&2
    sleep 1
done

echo "GAGAL: $url tidak sehat" >&2
exit 1