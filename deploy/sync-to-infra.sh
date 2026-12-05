#!/bin/sh
# Copies the app source into homelab-infra/apps/scoutification/src (shipped as ConfigMaps).
# Commit + push homelab-infra afterwards; ArgoCD rolls the pods.
#   deploy/sync-to-infra.sh [path-to-homelab-infra]   (default ~/dev/projects/homelab-infra)
set -eu
REPO=$(cd "$(dirname "$0")/.." && pwd)
DEST=${1:-$HOME/dev/projects/homelab-infra}/apps/scoutification/src
[ -d "$(dirname "$DEST")" ] || { echo "no $(dirname "$DEST")" >&2; exit 1; }
mkdir -p "$DEST"
cp "$REPO/backend/app.py" "$REPO/backend/schema.sql" "$DEST/"
cp "$REPO/backend/requirements.txt" "$DEST/api-requirements.txt"
cp "$REPO/frontend/index.html" "$REPO/frontend/app.js" "$REPO/frontend/config.js" "$REPO/frontend/style.css" "$DEST/"
cp "$REPO/dashboard/dashboard.py" "$DEST/"
cp "$REPO/dashboard/requirements.txt" "$DEST/dashboard-requirements.txt"
echo "synced to $DEST at $(git -C "$REPO" rev-parse --short HEAD)$(git -C "$REPO" diff --quiet || echo ' (+ uncommitted changes)')"
