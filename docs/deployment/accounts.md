# Accounts

Everything at the site's address needs a login: the app, its documentation at `/docs`,
and anything else Caddy serves. The accounts are kept by Authentik.

An admin is a member of the `authentik Admins` group. Admins can change everything in
Authentik, and they are the ones told when someone asks for an account.

## Addresses

Authentik's pages are on the site's own domain, under `/auth/`: `docker-compose.yml`
serves Authentik there (`AUTHENTIK_WEB__PATH`), so it needs no domain of its own. The
rest of each address is Authentik's; `if` is short for *interface*. On this page,
`metadata.example.org` stands for your `SERVER_NAME`; on your own machine it is
`metasource.localhost`.

| Page | Address | For |
|---|---|---|
| Admin interface | `https://metadata.example.org/auth/if/admin/` | admins: approving and managing users |
| User settings | `https://metadata.example.org/auth/if/user/` | everyone: their own name, email and password |
| Login | `https://metadata.example.org/auth/if/flow/default-authentication-flow/` | where the site sends anyone not logged in |
| Request an account | `https://metadata.example.org/auth/if/flow/metasource-enrollment/` | linked from the login page |
| Reset a password | `https://metadata.example.org/auth/if/flow/metasource-recovery/` | linked from the login page |
| Log out | `https://metadata.example.org/outpost.goauthentik.io/sign_out` | everyone |

`metasource-enrollment` and `metasource-recovery` are the names the blueprint gives
those flows ([What is set in the repository](#what-is-set-in-the-repository)).

After logging in you land where you started: the app, when you started from the app.
`akadmin` is the exception: it always lands on the admin interface
([The first admin](#the-first-admin)).
Logging out, registering and resetting a password all end on the app too, which then
asks for a login that returns there. Only a login started from one of Authentik's own
addresses, `/auth/` for example, ends on Authentik's page of applications, its
*library*; **Metadata from sources** there opens the app.

Authentik's addresses end in a slash: `/auth/if/admin`, without it, is *Not Found* in
Authentik itself. Caddy adds the slash to `/auth/if/admin` and `/auth/if/user`, the two
you are likely to type.

## The first admin

The first admin, `akadmin`, is made on the first start from `AUTHENTIK_BOOTSTRAP_EMAIL`
and `AUTHENTIK_BOOTSTRAP_PASSWORD` ([Setup](setup.md#the-logins-variables)). Change its
password in the user settings, and remove the bootstrap password from `.env`.

You can keep `akadmin` as your own account, or add your own account to the
`authentik Admins` group and keep `akadmin` as a spare for when yours is locked out.

Logging in as `akadmin` ends on the admin interface, wherever the login started. Open
the site's address again to use the app. Other admins land where they started, as
everyone does.

## How someone gets an account

1. **They ask.** Under the login form, **Need an account? Sign up.** opens *Request an
   account*: a username, their name, their email and a password.
2. **The account waits.** It is created *inactive*, and cannot log in. The page tells
   them an administrator has been told, and that they can log in once approved.
3. **The admins are told.** Every admin gets an email naming the person, if the email
   account is set up, and a notification in Authentik, the bell at the top of its pages.
4. **You approve it.** In the admin interface, go to **Directory › Users**, open the
   user, and click **Activate**.
5. **You tell them.** Authentik does not tell a user their account was approved.

To refuse a request, delete the account: **Directory › Users**, select it, **Delete**.

## Adding someone yourself

1. **Directory › Users**, **New User**, then **Internal User**.
2. Fill in the username, display name and email, leave **Active** on, and click
   **Create**.
3. Open the user, click **Reset password**, and set one.
4. Give them the password, and ask them to change it in their user settings.

## Everyday tasks

All in the admin interface, starting from **Directory › Users** and the user's page:

| To | Do |
|---|---|
| Approve a waiting account | **Activate** |
| Set someone's password | **Reset password** |
| Block someone, keeping the account | **Deactivate**; **Activate** undoes it |
| Remove someone | select them in the list, **Delete** |
| Make someone an admin | the **Groups** tab, **Add to existing group**, `authentik Admins` |
| Log someone out everywhere | the **Sessions** tab, select the sessions, **Delete** |

Waiting accounts are the inactive ones in **Directory › Users**.

## Forgotten passwords

Under the login form, **Forgot username or password?** asks for a username or email,
and emails a link that is valid for 30 minutes and sets a new password. Opened in
another browser than the one that asked for it, Authentik first asks the person to
confirm. A reset never activates an account that is still waiting for approval.

### Without email

Without the email account ([Setup](setup.md#the-logins-variables)), everything else
works, with two differences:

- **Nobody is emailed about a request.** Look at Authentik's notifications, or for
  inactive users in **Directory › Users**.
- **Forgot username or password? cannot send its link.** Set the person a new password
  yourself, with **Reset password**.

## Logging out

The app's top right corner shows whoever is logged in, their initials and name, with
**Log out** beside them; the email is the name's tooltip. **Log out** goes to the app
first, `https://metadata.example.org/?log_out=1`, which deletes the user's workspace,
then on to `https://metadata.example.org/outpost.goauthentik.io/sign_out`, which logs
out of the app and of Authentik. Left of the name is **Data storage**, the page a user
connects their storage on; it also opens by itself after logging in.

The app learns the user from the headers Caddy adds once Authentik lets a request
through (`demo/components/login_status.py`). Run without the login, as `make demo`
runs it, there are no such headers and the corner shows neither.

## What is set in the repository

What the login does is kept in the repository rather than clicked together in the admin
interface, so a new server is set up the same way:

| File | Holds |
|---|---|
| `authentik/blueprints/access-control.yaml` | the registration, password reset and logout flows; the notification to the admins; `akadmin` landing on the admin interface; the app behind the login |
| `authentik/templates/account_request.*` | the email the admins get about a request |

The first is an Authentik [blueprint](https://docs.goauthentik.io/customize/blueprints/).
Authentik applies it when it starts, when the file changes, and every hour. An edit made
in the admin interface to anything the blueprint sets is therefore overwritten: change
the file instead. To change the page a person sees after asking for an account, for
example, edit the `enrollment-pending` prompt in the blueprint.

Authentik notices a changed file on Linux. Where it does not, or after changing
`SERVER_NAME`, apply the blueprint by hand: **Customization › Blueprints**, the
*metadata-from-sources - access control* row, **Apply**.

Users, groups and passwords are not in the repository: they are in Authentik's
database, the `authentik_database` volume. `docker compose down -v` deletes them all.
[Maintenance](maintenance.md#backing-up) shows how to back them up, and how to restore them.
