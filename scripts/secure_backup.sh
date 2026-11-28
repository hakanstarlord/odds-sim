#!/usr/bin/env bash
# SQLite yedegini plaintext birakmadan age ile sifreler ve 30 gun saklar.
set -euo pipefail
umask 077

ROOT=/opt/odds_simulator
DB="$ROOT/data/odds_sim.db"
BACKUP_DIR="$ROOT/data/encrypted_backups"
RECIPIENT=${BACKUP_AGE_RECIPIENT:-}

[[ -n "$RECIPIENT" ]] || { echo "HATA: BACKUP_AGE_RECIPIENT yok" >&2; exit 2; }
command -v age >/dev/null || { echo "HATA: age kurulu degil" >&2; exit 2; }
[[ -f "$DB" && ! -L "$DB" ]] || { echo "HATA: DB normal dosya degil" >&2; exit 2; }
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
[[ -d /dev/shm && -w /dev/shm ]] || {
  echo "HATA: plaintext yedek icin RAM tabanli /dev/shm kullanilamiyor" >&2; exit 2; }

stamp=$(date -u +%Y%m%dT%H%M%SZ)
plain=$(mktemp "/dev/shm/odds-$stamp.XXXXXXXX.db")
encrypted="$BACKUP_DIR/odds-$stamp.db.age"
encrypted_tmp="$BACKUP_DIR/.odds-$stamp.$$.tmp.age"
cleanup() { rm -f -- "$plain" "$encrypted_tmp"; }
trap cleanup EXIT

sqlite3 "$DB" ".backup '$plain'"
sqlite3 "$plain" 'PRAGMA quick_check' | grep -qx ok
age --recipient "$RECIPIENT" --output "$encrypted_tmp" "$plain"
mv "$encrypted_tmp" "$encrypted"
chmod 600 "$encrypted"
find "$BACKUP_DIR" -maxdepth 1 -type f -name 'odds-*.db.age' -mtime +30 -delete
echo "SIFRELI YEDEK OK: $encrypted"
