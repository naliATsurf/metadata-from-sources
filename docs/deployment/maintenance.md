# Maintenance

## Watching the logs

Use the repository helper:

```bash
make docker-logs
```

or plain Compose:

```bash
docker compose logs -f metadata-demo
docker compose logs -f caddy
docker compose logs -f authentik-server authentik-worker
```

The Streamlit container should show `streamlit run demo_app.py`. Caddy should
show certificate provisioning logs the first time it starts, then proxy requests
to `metadata-demo:8501`.

## Updating

Pull the latest code, rebuild the image, and restart:

```bash
git pull
docker compose up -d --build
```

or `sh deploy.sh`, which does both. With images built on your own computer, see
[Deploy built images](images.md#updating) instead. When the update changes the
`Caddyfile`, restart Caddy too: it reads the file it was started with, and a replaced
file is not seen until then.

```bash
docker compose restart caddy
```

To stop the service:

```bash
docker compose down
```

The Caddy certificate cache, Authentik's accounts, and the users' saved data storage
with the key it is encrypted with, are stored in named Docker volumes.
Use plain `docker compose down` for normal restarts so they are kept: `-v` deletes them.

Authentik's version is pinned in `docker-compose.yml` (`x-authentik-image`). To upgrade
it, change the tag and read [its release notes](https://docs.goauthentik.io/releases/)
first: upgrade one release at a time, and back up the accounts before.

## Backing up

What the server keeps, in Docker volumes:

| What | Volume | Without it |
|---|---|---|
| The accounts: users, groups, password hashes | `authentik_database` | everyone asks for an account again |
| The users' saved data storage: share links, passwords, access keys | `metasource_connections` | users add their storage again |
| The key the saved storage is encrypted with | `metasource_key` | the saved storage cannot be read |
| Authentik's own files, such as uploaded icons | `authentik_data` | they are uploaded again |

Nothing else needs a backup. A user's workspace is deleted at log-out, and results are
saved in the user's own storage. Caddy fetches its certificates again. The code and the
images you build again, and `.env` is your own copy: `deployment_materials/.env.deployment`
when you [deploy built images](images.md).

`backup.sh`, beside `docker-compose.yml`, saves all four while the service runs:

```bash
sh backup.sh                 # into backups/<time>/ and backups/<time>-key/
sh backup.sh /mnt/backups    # or into another folder
```

It writes `authentik.sql.gz`, `metasource_connections.tar.gz` and
`authentik_data.tar.gz` into one folder, and `metasource_key.tar.gz` into another,
ending in `-key`, both readable by you only. Each file is read inside its own
container, so nothing is downloaded. A run that fails stops there: delete its folders.

- **Copy both folders off the server**, and keep the key's apart from the rest. With
  the saved storage, the key opens every user's share passwords and access keys. On
  your computer, the backup folders go in `deployment_materials/backups/`, beside
  `.env.deployment` ([Deploy built images](images.md#everything-in-deployment_materials));
  keep the `-key` folders somewhere else, such as another disk.
- **Keep them as safe as `.env`**: the accounts hold everyone's email address and
  password hash.
- **Keep `.env` with them.** The accounts are of use only with the same
  `AUTHENTIK_SECRET_KEY` and `AUTHENTIK_DB_PASSWORD`.

To back up every night, at three, add it to root's crontab (`sudo crontab -e`), with
the path to your folder:

```text
0 3 * * * cd /home/<you>/metadata-from-sources && sh backup.sh >> backups/backup.log 2>&1
```

Old backups stay until you delete them.

## Restoring

On a new server, or one whose volumes are gone: the same `.env`, the images built or
loaded, and the backup's two folders copied beside `docker-compose.yml`.

```bash
b=backups/2026-11-20_030000      # the backup to restore; its key is in $b-key

# 1. The database alone, still empty, and the accounts into it
sudo docker compose up -d authentik-postgresql
until sudo docker compose exec -T authentik-postgresql pg_isready -U authentik; do sleep 2; done
gunzip -c $b/authentik.sql.gz | sudo docker compose exec -T authentik-postgresql \
    psql -q -v ON_ERROR_STOP=1 -U authentik -d authentik

# 2. Everything else, then the files into their volumes
sudo docker compose up -d --no-build
sudo docker compose exec -T metadata-demo tar xzf - -C /var/lib/metasource/connections < $b/metasource_connections.tar.gz
sudo docker compose exec -T metadata-demo tar xzf - -C /var/lib/metasource/key < $b-key/metasource_key.tar.gz
sudo docker compose exec -T authentik-server tar xzf - -C /data < $b/authentik_data.tar.gz
sudo docker compose restart
```

- **The accounts go in before Authentik starts for the first time.** Authentik fills
  an empty database with its own tables on its first start, and the backup does not
  load over them. To restore on a server that already ran, stop it, then delete its
  database volume alone, which the backup replaces:
  `sudo docker compose down` and `sudo docker volume rm metadata-from-sources_authentik_database`.
  `sudo docker volume ls` shows the volumes' names.
- **The files go in before anyone uses the app.** The app makes a new key the first
  time someone saves their storage, and storage saved with that key is lost when the
  old key is restored over it.
- `--no-build` starts the images already there. On a server that builds its own, run
  `sh deploy.sh` first.

## Troubleshooting

If the page does not load, check:

```bash
docker compose ps
docker compose logs metadata-demo
docker compose logs caddy
docker compose logs authentik-server authentik-worker
```

Common causes:

- The endpoint the profile names is not defined in `.env`, or its key is missing: the
  app starts, but a run with a model stops, naming the endpoints `.env` does define.
- Port `80` or `443` already in use: stop the existing service or change the
  published ports in `docker-compose.yml`.
- `SERVER_NAME` is missing or is not a public DNS name: set it in `.env` to the
  domain that points at the server.
- Every page answers *Not Found*: the login does not know the site's address yet.
  Authentik is still starting, or `SERVER_NAME` changed since the blueprint was
  applied: apply it by hand ([Accounts](accounts.md#what-is-set-in-the-repository)).
- An Authentik page says *Not Found*: its address is missing the slash at the end
  ([Accounts](accounts.md#addresses)).
- After logging in you land on Authentik's page of applications, `/auth/if/user/#/library`:
  the login was started from an Authentik address rather than from the app. Open the
  site's address, or **Metadata from sources** on that page
  ([Accounts](accounts.md#addresses)).
- After logging in, the browser goes round in a loop: `SERVER_NAME` is `localhost`.
  Use another name ([Test it on your own machine](local-test.md)).
- No emails: check the `AUTHENTIK_EMAIL__*` variables, send a test email, and look
  for the error in `docker compose logs authentik-worker`:
  ```bash
  docker compose exec authentik-worker ak test_email you@example.org
  ```
- Domain not routed to the server: test with:
  ```bash
  curl -H 'Host: metadata.example.org' http://SERVER_IP/
  ```
