# Test it on your own machine

The same setup runs locally. Caddy recognises a `.localhost` name and uses a certificate
of its own instead of asking Let's Encrypt, so nothing leaves your machine. With Docker
Desktop running and ports `80` and `443` free:

1. Add the deployment variables to your local `.env` ([Setup](setup.md#2-create-env)),
   with `SERVER_NAME=metasource.localhost`. Not `localhost` itself: Authentik runs on
   `localhost` inside its container, and with the same name outside it the login loops.
   The email variables can stay unset.
2. Build and start: `docker compose up --build` (add `-d` to run it in the background).
3. Open `https://metasource.localhost/` in Chrome or Firefox, which send any `.localhost`
   name to your machine, and accept the certificate warning, or run
   `docker compose exec caddy caddy trust` once to stop it. Log in as `akadmin`: you
   land on Authentik's admin interface.
   `localhost:8501` refuses to connect: the app is reachable only through Caddy.
4. Try what [Accounts](accounts.md) describes: ask for an account in a private window,
   approve it as `akadmin`, and log in with it.
5. Stop with `docker compose down`, or `docker compose down -v` to start again from no
   accounts at all.

From a terminal, a page without the login answers with a redirect to it:

```bash
curl -k --resolve metasource.localhost:443:127.0.0.1 -o /dev/null -w '%{http_code}\n' https://metasource.localhost/docs/
```
