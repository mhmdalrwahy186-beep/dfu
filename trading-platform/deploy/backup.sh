#!/bin/sh
# Runs inside the `backup` container: one compressed pg_dump per day,
# dumps older than 14 days are pruned. Copy /backups off-host as well.
while true; do
  pg_dump -h db -U aegis -Fc aegis > "/backups/aegis-$(date +%Y%m%d-%H%M).dump"
  find /backups -name 'aegis-*.dump' -mtime +14 -delete
  sleep 86400
done
