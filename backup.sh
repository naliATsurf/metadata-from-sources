#!/bin/sh
# Back up what the server keeps (docs/deployment/maintenance.md, "Backing up"): the
# accounts, the users' saved data storage, the key it is encrypted with, and
# Authentik's own files. Run it on the server, beside docker-compose.yml, while the
# service runs:
#
#   sh backup.sh              # into backups/<time>/ and backups/<time>-key/
#   sh backup.sh <folder>     # into <folder>/<time>/ and <folder>/<time>-key/
#
# The key goes in a folder of its own: with the saved storage it opens every user's
# share passwords and access keys, so the two are kept apart. Each file is read inside
# its own container, so the volumes' names do not matter and nothing is downloaded.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
dest=${1:-$here/backups}
umask 077                                  # the files hold secrets: yours alone
mkdir -p "$dest"
dest=$(cd "$dest" && pwd)
cd "$here"

stamp=$(date +%Y-%m-%d_%H%M%S)
out="$dest/$stamp"
key="$dest/$stamp-key"
mkdir "$out" "$key"

compose() { sudo docker compose "$@"; }

echo "Accounts -> $out/authentik.sql.gz"
compose exec -T authentik-postgresql pg_dump -U authentik authentik > "$out/authentik.sql"
gzip "$out/authentik.sql"

echo "Saved data storage -> $out/metasource_connections.tar.gz"
compose exec -T metadata-demo tar czf - -C /var/lib/metasource/connections . \
    > "$out/metasource_connections.tar.gz"

echo "Authentik's files -> $out/authentik_data.tar.gz"
compose exec -T authentik-server tar czf - -C /data . > "$out/authentik_data.tar.gz"

echo "The key -> $key/metasource_key.tar.gz"
compose exec -T metadata-demo tar czf - -C /var/lib/metasource/key . \
    > "$key/metasource_key.tar.gz"

echo "Done. Copy $out and $key off the server, and keep them apart."
