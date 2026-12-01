# Deploy built images

Build the two images on your own computer and copy them to the server as a file. The
server then needs no clone of the repository, no access to GitHub, no registry, and no
build. Everything else — the server, `.env`, the first login — is as in [Setup](setup.md).

## What goes to the server

- **Two images**, built from the repository: `metadata-from-sources-demo`, the app, and
  `metadata-from-sources-proxy`, Caddy with this documentation inside.
- **Four files and folders** the services read: `docker-compose.yml`, `Caddyfile`,
  `authentik/blueprints/` and `authentik/templates/`; and `backup.sh`
  ([Backing up](maintenance.md#backing-up)).
- **Your `.env.deployment`**, filled in for the server ([Setup, step 2](setup.md#2-create-env)),
  which becomes its `.env`.

The server pulls the other three images itself, Postgres and Authentik, from their
public registries.

An image holds only what git holds. `.dockerignore` leaves out everything else, so an
image built on your computer holds what one built from a fresh clone holds: not your
`.env`, nor your datasets, schemas and results under `data/`, only the example
dataset `data/quickstart` and its schema.

## Everything in `deployment_materials/`

Keep what a deployment needs, and what it makes, in one folder in the repository's
folder: `deployment_materials/`. Git and the image build leave the whole folder out, so
nothing in it is committed or built into an image.

```text
deployment_materials/
├── .env.deployment            the server's settings and keys: its .env
├── metasource-images.tar.gz   the two images (step 2)
├── metasource-deploy.tar.gz   the files the services read (step 2)
└── backups/                   backups copied off the server (Backing up)
```

## Your `.env.deployment`

Fill it in from `.env.template` once, with the server's own values: its `SERVER_NAME`,
and Authentik's two random values made for it, not those of a local test.

```bash
mkdir -p deployment_materials
cp .env.template deployment_materials/.env.deployment
```

It is not your own `.env`, the one `make demo` reads, which stays at the top of the
repository. Keep the name, with the dot in front: git and the image build leave out
every `.env.*` at the top of the repository too, so a copy left there by mistake is
never committed nor built into an image.

It holds every key the server has: send it to the server only, and keep it nowhere else
online.

## 1. Build, on your computer

Build from the code you mean to deploy: the build takes the folder as it is, changes
not yet committed too. `main`, up to date, for example:

```bash
git switch main && git pull --ff-only
```

Build for the server's processor. On the server, `uname -m` says which: `x86_64` is
`linux/amd64`, `aarch64` is `linux/arm64`. A Mac with Apple silicon builds `linux/arm64`
unless told otherwise, and builds another platform more slowly, by emulation.

```bash
docker build --platform linux/amd64 --target demo  -t metadata-from-sources-demo .
docker build --platform linux/amd64 --target proxy -t metadata-from-sources-proxy .
```

Neither reads `.env`: nothing in it is built into an image.

## 2. Pack and copy

From the repository's folder. The two files are made in `deployment_materials/`, and
sent with `.env.deployment`:

```bash
mkdir deployment_materials
docker save metadata-from-sources-demo metadata-from-sources-proxy \
    | gzip > deployment_materials/metasource-images.tar.gz
tar czf deployment_materials/metasource-deploy.tar.gz docker-compose.yml Caddyfile backup.sh \
    authentik/blueprints authentik/templates
cd deployment_materials
scp metasource-images.tar.gz metasource-deploy.tar.gz .env.deployment <server>:
cd ..
```

## 3. Load and start, on the server

The first time, with Docker Engine and the Compose plugin installed, ports `80` and `443`
open, and the domain pointing at the server ([Setup](setup.md#1-prepare-the-server)):

```bash
mkdir -p metadata-from-sources && cd metadata-from-sources
tar xzf ~/metasource-deploy.tar.gz
mv ~/.env.deployment .env && chmod 600 .env
gunzip -c ~/metasource-images.tar.gz | sudo docker load
sudo docker compose up -d --no-build
```

`--no-build` runs the images loaded: there is no code here to build from. `chmod 600`
lets only you read the keys. Then log in as in
[Setup, step 4](setup.md#4-after-the-first-login), and take
`AUTHENTIK_BOOTSTRAP_PASSWORD` out of `.env.deployment` as well as out of the server's
`.env`: it is read on the first start only, and a copy sent later would bring it back.

## Updating

Steps 1 and 2 again, then on the server:

```bash
cd metadata-from-sources
tar xzf ~/metasource-deploy.tar.gz
mv ~/.env.deployment .env && chmod 600 .env
gunzip -c ~/metasource-images.tar.gz | sudo docker load
sudo docker compose up -d --no-build
```

- Compose starts the app and Caddy again on the new images. The volumes are kept: the
  accounts, the users' saved data storage and its key, the certificates.
- `.env.deployment` is the server's `.env`, sent again with each update: change it in
  `deployment_materials/`, never on the server, where the next update would overwrite
  it. Compare it with `.env.template` for variables a release adds.
- When only the `Caddyfile` changed, restart Caddy, which reads it at start only:
  `sudo docker compose restart caddy`.
- To go back, load the previous `metasource-images.tar.gz` and start again. Step 2
  writes over it, so to keep it, rename it in `deployment_materials/` first, for example
  with its date. Images no longer used take room on the server until
  `sudo docker image prune`.

A server that cannot reach the public registries needs the other three images too:
pull them on your computer for its platform, then add them to `docker save`:

```bash
docker pull --platform linux/amd64 postgres:16-alpine
docker pull --platform linux/amd64 ghcr.io/goauthentik/server:2026.8.3
```

The tags are those in `docker-compose.yml`.
