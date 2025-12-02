#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/opt/cultural-vault"
DATA_DIR="$PROJECT_DIR/volumes/data"
QDRANT_DIR="$PROJECT_DIR/volumes/qdrant_storage"
TMP_DIR="/tmp/cultural_backup"
RCLONE_REMOTE="${RCLONE_REMOTE:-cultural-backups}"
RETENTION_DAYS=30

mkdir -p "$TMP_DIR"
cd "$TMP_DIR"

TS=$(date +"%F_%H%M%S")
ARCHIVE_NAME="cultural_backup_${TS}.tar.gz"

echo "[backup] creating archive"
tar -czf "$ARCHIVE_NAME" -C "$PROJECT_DIR" volumes/data volumes/qdrant_storage

echo "[backup] uploading to rclone remote: ${RCLONE_REMOTE}"
rclone copyto "$ARCHIVE_NAME" "${RCLONE_REMOTE}/${ARCHIVE_NAME}" --progress

echo "[backup] pruning remote files older than ${RETENTION_DAYS} days"
rclone delete --min-age ${RETENTION_DAYS}d "${RCLONE_REMOTE}"

echo "[backup] cleanup"
rm -f "$ARCHIVE_NAME"
rmdir "$TMP_DIR"
echo "[backup] done"