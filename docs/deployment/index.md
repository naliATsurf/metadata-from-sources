# Deploying the demo

The demo app and this documentation run on a server with Docker Compose, behind Caddy
with automatic HTTPS, and behind a login. `deploy.sh` does the routine part; these pages
are everything around it.

- [Setup](setup.md): the server, `.env`, the first start and the first login.
- [Accounts](accounts.md): who can log in, approving the people who ask, and managing
  users in Authentik.
- [Maintenance](maintenance.md): logs, updates, backups, and what to check when
  something is wrong.
- [Test it on your own machine](local-test.md): the same setup on `metasource.localhost`.
- [Deploy built images](images.md): build on your own computer, copy the images to the
  server as a file, and start them there, with no clone and no registry.

## What runs

Five services, from `docker-compose.yml`:

- `metadata-demo`: builds the app image from `Dockerfile`, or runs one built elsewhere
  ([Deploy built images](images.md)), and runs Streamlit on port `8501` inside the
  Compose network.
- `caddy`: exposes ports `80` and `443`, gets and renews TLS certificates, and serves
  the app and the documentation at `/docs`. It asks Authentik about every request, and
  sends a visitor who has not logged in to the login page. The documentation is built
  into the Caddy image (the `proxy` stage of the `Dockerfile`), so every `--build`
  rebuilds it.
- `authentik-server`, `authentik-worker` and `authentik-postgresql`:
  [Authentik](https://goauthentik.io), the login. It holds the accounts, lets people
  ask for one, tells the admins, and resets passwords by email. Caddy serves it under
  `/auth/`. What it does is set in the repository, in `authentik/`
  ([Accounts](accounts.md#what-is-set-in-the-repository)).

The server needs about 2 GB of memory beyond the app's, for Authentik and its database.

```{toctree}
:hidden:

setup
accounts
maintenance
local-test
images
```
