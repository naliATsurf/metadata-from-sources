# Setup

## 1. Prepare the server

Install Docker Engine and the Compose plugin on the server, then clone the
repository:

```bash
git clone https://github.com/naliATsurf/metadata-from-sources.git
cd metadata-from-sources
```

The repository is public: the clone asks for no login.

Nothing under `data/` needs copying: each user works in a workspace of their own, and
only the example dataset, `data/quickstart`, which is in git, is offered beside it
([Researchers' own data](#researchers-own-data)).

To build the images on your own computer instead, and copy them to the server with no
clone at all, see [Deploy built images](images.md).

The server must allow inbound traffic on ports `80` and `443`. Caddy uses port
`80` for the HTTP-to-HTTPS redirect and Let's Encrypt validation, then serves
the app over HTTPS on port `443`.

## 2. Create `.env`

Docker Compose loads `.env` for both Compose variables and application
configuration. Start from the template, which lists every variable `.env` holds:

```bash
cp .env.template .env
```

For a server, fill in at least these:

```bash
LLM_ENDPOINT_<NAME>_URL=https://your-endpoint.example.org/v1
LLM_ENDPOINT_<NAME>_KEY=your_api_key
SERVER_NAME=metadata.example.org

AUTHENTIK_SECRET_KEY=...
AUTHENTIK_DB_PASSWORD=...
AUTHENTIK_BOOTSTRAP_EMAIL=you@example.org
AUTHENTIK_BOOTSTRAP_PASSWORD=...

AUTHENTIK_EMAIL__HOST=smtp.example.org
AUTHENTIK_EMAIL__PORT=587
AUTHENTIK_EMAIL__USERNAME=...
AUTHENTIK_EMAIL__PASSWORD=...
AUTHENTIK_EMAIL__USE_TLS=true
AUTHENTIK_EMAIL__FROM=metadata@example.org
```

`<NAME>` is the name of the endpoint `settings/default.yaml` picks (`llm.endpoint`),
which the image carries along with the model each LLM role runs on. The endpoint is any
OpenAI-compatible one, self-hosted or hosted. A variable set in `.env` wins over the
profile, for a server that should run differently from the repository: `LLM_ENDPOINT`
to pick another endpoint by name, `LLM_MODEL_COLUMN_MATCHER` and so on for a model.

Set `SERVER_NAME` to the public domain that resolves to your server. Caddy needs
a real hostname for public Let's Encrypt certificates.

### The login's variables

In the template they are commented out: remove the `# ` in front of each, and give it a
value. Keep each variable on one line only, not a commented copy beside a filled one.

| Variable | What to put |
|---|---|
| `SERVER_NAME` | The domain that points at the server. On your own machine, `metasource.localhost` ([Test it on your own machine](local-test.md)). |
| `AUTHENTIK_SECRET_KEY` | A long random value (below). |
| `AUTHENTIK_DB_PASSWORD` | Another long random value. |
| `AUTHENTIK_BOOTSTRAP_EMAIL` | Your address. It is the first admin's, and gets the emails about accounts to approve. |
| `AUTHENTIK_BOOTSTRAP_PASSWORD` | A password for the first admin, whose username is `akadmin`. |
| `AUTHENTIK_EMAIL__HOST` | Your email provider's SMTP server, from its help pages or settings. |
| `AUTHENTIK_EMAIL__PORT` | `587` for most providers, `465` if yours says so. |
| `AUTHENTIK_EMAIL__USE_TLS`, `AUTHENTIK_EMAIL__USE_SSL` | `true` and `false` with port `587`; `false` and `true` with port `465`. |
| `AUTHENTIK_EMAIL__USERNAME` | The email account's login, usually its full address. |
| `AUTHENTIK_EMAIL__PASSWORD` | Its password, or an app password (below). |
| `AUTHENTIK_EMAIL__FROM` | The address the emails come from: the same as the username. |

**The two random values.** Run this twice, and paste one result into each:

```bash
openssl rand -base64 60 | tr -d '\n'
```

Make them once and never change them: a new secret key logs everyone out, and a new
database password locks Authentik out of its own database. Make fresh ones on the server
rather than copying the ones on your machine.

**The first admin.** The two bootstrap variables are read on the first start only. Once
you have logged in, remove the password from `.env` (step 4).

**The email account.**

- An account with two-step sign-in, as Gmail, Microsoft 365 and many institutional
  accounts have, refuses its normal password here. Make an app password in the
  account's security settings, and use that.
- Keep `FROM` the same as `USERNAME`: most providers refuse mail sent from any other
  address.
- Without these variables the rest still works: the admins see new accounts in
  Authentik's notifications, but no email is sent, and nobody can reset their own
  password ([Accounts](accounts.md#without-email)).

**A `$` in a value.** Compose reads `$` as the start of a variable. Put such a value in
single quotes: `AUTHENTIK_EMAIL__PASSWORD='pa$$word'`. The `openssl` values never
contain one.

Compose refuses to start while `SERVER_NAME`, `AUTHENTIK_SECRET_KEY`,
`AUTHENTIK_DB_PASSWORD` or `AUTHENTIK_BOOTSTRAP_EMAIL` is missing or empty. Authentik is
given only its own variables, never the app's keys.

### Researchers' own data

Without this, every logged-in user reads the same `data/` folder, the one the image
carries. To let researchers connect their own storage on the **Data storage** page:

```bash
METASOURCE_STORAGE_HOSTS=cloud.example.org,s3.example.org
```

- `METASOURCE_STORAGE_HOSTS` lists, separated by commas, the hosts a remote storage may
  be on: a Nextcloud's, for folders shared by link, and an S3 object store's endpoint.
  The app reaches what a researcher types, so any other host is refused, and redirects
  are not followed. Unset, no storage can be added. The older
  `METASOURCE_NEXTCLOUD_HOSTS` is still read. Ask each Nextcloud's admin whether public
  links with a password, and with editing for results, are allowed.
- What a remote folder holds is listed by name, and only what a researcher picks is
  fetched. A run's results are written back into the researcher's Results folder as
  the run finishes: on Nextcloud that needs the share's *Allow upload and editing*, on
  an object store a key that may write to the bucket.
- Each user has a workspace of their own, switched on in `docker-compose.yml`
  (`METASOURCE_WORKSPACE_PER_SESSION`), not in `.env`, which `make demo` reads too. It
  is a folder in the container's temporary folder, named after a hash of the username:
  every tab and reload of one user finds it. Only the sample deposit, `data/quickstart`,
  is offered beside it, and nothing else under `data/`. **Log out** deletes it, then
  signs out; a folder unused for `METASOURCE_SESSION_IDLE_HOURS` hours (2 unless set) is
  deleted when a page loads, for a user who left without logging out.
- Each user's storage and workspace folders are saved encrypted in the
  `metasource_connections` volume, share passwords and access keys with them. The key
  is made by the app the first time someone saves, and kept in a volume of its own,
  `metasource_key`: there is nothing to make or set, and a deploy keeps both.
  `docker compose down -v` deletes them, and users then add their storage again. To use
  a key of your own instead, set `METASOURCE_CONNECTIONS_KEY` before anyone saves, and
  never change it.
- `METASOURCE_UPLOAD_LIMIT_MB` is how much one upload, or one folder fetched, may hold:
  500 unless set. One file sent from the browser is also limited by Caddy's
  `request_body` `max_size` in the `Caddyfile`, 50 MB, and by Streamlit's
  `server.maxUploadSize`, 200 MB.

A user's storage is saved under the username the login passes on. That is safe because
the app's port is not published: every request reaches it through Caddy, which sets the
username from the login.

## 3. Build and start the service

```bash
docker compose up -d --build
```

`deploy.sh` does steps 1 and 3 in one go, and on later runs updates the clone instead:
`sh deploy.sh` deploys `main`, `sh deploy.sh <branch>` another branch. Create `.env`
before the first run. With images built elsewhere, start them with
`docker compose up -d --no-build` ([Deploy built images](images.md)).

The first start takes a minute or two while Authentik sets up its database; until then
the site answers with an error. Then open it:

```text
https://metadata.example.org/
https://metadata.example.org/docs/
```

Both send you to the login page. Log in as `akadmin` with the bootstrap password, and
you land on Authentik's admin interface ([Accounts](accounts.md#the-first-admin)).

## 4. After the first login

1. Change the admin's password in Authentik's user settings,
   `https://metadata.example.org/auth/if/user/`, and remove
   `AUTHENTIK_BOOTSTRAP_PASSWORD` from `.env`.
2. If you set up the email account, send yourself a test email:

   ```bash
   docker compose exec authentik-worker ak test_email you@example.org
   ```

3. Read [Accounts](accounts.md): from now on, people ask for an account and you approve
   it.
