#!/usr/bin/env bash
# Use a private, disposable volume and the image's normal startup sequence.
set -euo pipefail

docker run --rm --network none \
  --tmpfs /data:uid=1000,gid=1000,mode=0770,size=512m \
  -e APP_BASE_URL=http://127.0.0.1:7860 -e EVENT_ID=hackritual-live-test \
  -e ADMIN_SEED_EMAILS=archivist@rite.local -e LOG_LEVEL=WARNING \
  --entrypoint /bin/bash "${1:-hackritual}" -ec '
    export JWT_SECRET="$(python -c "import secrets; print(secrets.token_hex(32))")"
    export ACCESS_KEY_SECRET="$(python -c "import secrets; print(secrets.token_hex(32))")"
    export ADMIN_PASSWORD="$(python -c "import secrets; print(secrets.token_hex(24))")"
    ./entrypoint.sh &
    server=$!
    trap "kill $server 2>/dev/null || true; wait $server || true" EXIT
    cd /app/backend
    python -m scripts.live_hackathon
  '
