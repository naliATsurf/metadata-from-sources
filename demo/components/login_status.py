"""Who is logged in, and a way to log out, when the demo runs behind the login.

The login is not the app's own. Deployed with Docker Compose, Caddy asks Authentik about
every request and passes the user on in ``X-Authentik-*`` headers (``Caddyfile``,
``docs/deployment/accounts.md``). Behind it, the top right corner shows the user,
initials in a coloured circle beside the name, with a link to log out. Run without it,
as ``make demo`` does, the headers are not there and nothing is shown.

Logging out goes through the app first (:data:`LOG_OUT_LINK`): it deletes the user's
workspace (:func:`demo.workspace.delete_on_log_out`), then sends the browser on to the
login's sign-out (:func:`leave`).

Left of the card, and alone without the login, is **Data storage**
(:func:`storage_button`), which opens the page a researcher connects their storage on.
It opens by itself on a user's first page after logging in
(:func:`first_after_log_in`).

Without the login in front, anyone could send these headers. The workspace and saved
data storage is kept by username all the same, because the app's own port is not
published: every request comes through Caddy, which sets them from the login.
"""

import hashlib
import time
from dataclasses import dataclass
from html import escape
from typing import Dict, Mapping, Optional

import streamlit as st

# Where Authentik's embedded outpost ends the session, the app's and Authentik's both.
LOG_OUT_URL = "/outpost.goauthentik.io/sign_out"

#: Where the log-out link goes first: the app, which deletes the user's workspace, then
#: sends the browser on to LOG_OUT_URL.
_LOG_OUT_PARAM = "log_out"
LOG_OUT_LINK = f"/?{_LOG_OUT_PARAM}=1"

# Dark enough for white initials in light and dark theme alike. A user keeps one colour:
# it is picked from their username, not at random.
AVATAR_COLOURS = ("#3B6EA5", "#2E7D5B", "#A0522D", "#7B4FA0",
                  "#B03A48", "#2F7F8A", "#8A6A1F", "#5A6270")

# Material Symbols "logout", drawn in the text colour.
_LOG_OUT_ICON = (
    '<svg aria-hidden="true" width="16" height="16" viewBox="0 -960 960 960" '
    'fill="currentColor"><path d="M200-120q-33 0-56.5-23.5T120-200v-560q0-33 '
    "23.5-56.5T200-840h280v80H200v560h280v80H200Zm440-160-55-58 102-102H360v-80h327"
    'L585-622l55-58 200 200-200 200Z"/></svg>'
)


@dataclass(frozen=True)
class LoggedInUser:
    username: str
    name: str
    email: str

    @property
    def initials(self) -> str:
        """The first letters of the first and last word of the name, or of the one word."""
        words = self.name.split()
        letters = words[0][:1] + words[-1][:1] if len(words) > 1 else self.name[:1]
        return letters.upper()

    @property
    def colour(self) -> str:
        digest = hashlib.sha256(self.username.encode()).digest()
        return AVATAR_COLOURS[digest[0] % len(AVATAR_COLOURS)]


def logged_in_user(headers: Mapping[str, str]) -> Optional[LoggedInUser]:
    """The user the login passed on, or None when the app runs without one."""
    by_name = {key.lower(): (value or "").strip() for key, value in headers.items()}
    username = by_name.get("x-authentik-username", "")
    if not username:
        return None
    return LoggedInUser(
        username=username,
        name=by_name.get("x-authentik-name") or username,
        email=by_name.get("x-authentik-email", ""),
    )


# The card's size in rem, estimated from the name so that Streamlit's toolbar can make
# exactly that much room left of its menu: the menu keeps the corner, and the toolbar's
# other items sit left of the card instead of under it. A name
# longer than NAME_CHARS is cut short with an ellipsis.
NAME_CHARS = 16
_REM_PER_CHAR = 0.55            # bold 0.875rem text, a little over the average letter
_CARD_WITHOUT_NAME = 7.4        # avatar, gaps, separator, and the icon with "Log out"
_CARD_ON_A_PHONE = 7.25         # avatar and "Log out" only
_MENU_EDGE = 3.0               # the menu's left edge from the window's: 1rem margin, 2rem wide
_GAP = 0.5                     # between the card and the menu, and the card and the rest


def card_width(user: LoggedInUser) -> float:
    """The card's width in rem on a wide screen: grows with the name, up to NAME_CHARS."""
    return round(_CARD_WITHOUT_NAME + _REM_PER_CHAR * min(len(user.name), NAME_CHARS), 2)


def card(user: LoggedInUser) -> str:
    """The user as HTML, pinned to the top right corner: avatar, name, and a log-out link.

    It sits in Streamlit's header bar, just left of the menu, and stays there as the page
    scrolls. The style block widens the space before the menu to fit it, hides the Deploy
    button (meaningless on a server), and takes the element holding the card out of the
    page's flow, so the page starts where it did. On a phone-width screen the name is
    left out; the avatar's tooltip carries it, and the email.

    Every value is escaped, so a name cannot bring markup of its own. No blank or
    indented line, since markdown would read an HTML block broken that way as text. The
    link replaces the page rather than opening a tab: logging out is leaving the app.
    """
    name, email = escape(user.name), escape(user.email or user.username)
    wide, phone = card_width(user), _CARD_ON_A_PHONE
    style = (
        '[data-testid="stElementContainer"]:has(.login-status),'
        ".element-container:has(.login-status){position:absolute;margin:0}"
        '[data-testid="stAppDeployButton"]{display:none}'
        f'[data-testid="stMainMenu"]{{margin-left:{wide + 2 * _GAP}rem}}'
        f".login-status{{position:fixed;top:0.75rem;right:{_MENU_EDGE + _GAP}rem;z-index:999991;"
        f"width:{wide}rem;display:flex;justify-content:flex-end;align-items:center;"
        "gap:0.5rem;font-size:0.875rem}"
        ".login-status .avatar{flex:none;width:2rem;height:2rem;border-radius:50%;"
        f"background:{user.colour};color:#fff;display:flex;align-items:center;"
        "justify-content:center;font-weight:600;font-size:0.8rem}"
        f".login-status .name{{font-weight:600;max-width:{_REM_PER_CHAR * NAME_CHARS}rem;"
        "overflow:hidden;text-overflow:ellipsis;white-space:nowrap}"
        ".login-status .separator{opacity:0.4}"
        ".login-status a{display:inline-flex;align-items:center;gap:0.25rem;white-space:nowrap}"
        f"@media (max-width:640px){{.login-status{{width:{phone}rem}}"
        ".login-status .name,.login-status .separator{display:none}"
        f'[data-testid="stMainMenu"]{{margin-left:{phone + 2 * _GAP}rem}}}}'
    )
    return (
        f"<style>{style}</style>"
        '<div class="login-status">'
        f'<div class="avatar" title="{name} · {email}">{escape(user.initials)}</div>'
        f'<span class="name" title="{email}">{name}</span>'
        '<span class="separator" aria-hidden="true">|</span>'
        f'<a href="{LOG_OUT_LINK}" target="_self">{_LOG_OUT_ICON}Log out</a>'
        "</div>"
    )


def _request_headers() -> Mapping[str, str]:
    return st.context.headers


#: When each user last opened a page, by username, in this server's memory; and where a
#: session notes that it was asked whether it is its user's first after logging in.
_LAST_SEEN: Dict[str, float] = {}
_CHECKED = "login_status.checked"


def first_after_log_in(idle_seconds: float, *, now: Optional[float] = None) -> bool:
    """Whether this session is its user's first since logging in: they logged out since
    they were last seen, were not seen for ``idle_seconds``, or not since the app
    started. Asked once a session, so a later page of it never is; without the login,
    never.

    The login does not say when someone logs in, so this is the app's own guess: a
    reload or another tab, soon after the last, is not a new log-in.
    """
    user = logged_in_user(_request_headers())
    if user is None:
        return False
    now = time.time() if now is None else now
    seen = _LAST_SEEN.get(user.username)
    _LAST_SEEN[user.username] = now
    if st.session_state.get(_CHECKED):
        return False
    st.session_state[_CHECKED] = True
    return seen is None or now - seen > idle_seconds


def forget_seen() -> None:
    """Forget when the logged-in user was last seen, as they log out: their next page is
    the first after logging in again."""
    user = logged_in_user(_request_headers())
    if user is not None:
        _LAST_SEEN.pop(user.username, None)


def logging_out() -> bool:
    """Whether the page was opened by the log-out link, by someone logged in."""
    return (st.query_params.get(_LOG_OUT_PARAM) == "1"
            and logged_in_user(_request_headers()) is not None)


def leave() -> None:
    """Send the browser on to the login's sign-out, with a link to it should it stay."""
    st.html(f"<script>window.location.replace({LOG_OUT_URL!r})</script>",
            unsafe_allow_javascript=True)
    st.markdown(f'Logging out… If this page stays, <a href="{LOG_OUT_URL}" '
                'target="_self">log out here</a>.', unsafe_allow_html=True)


#: The Data storage button's key, and its width in rem: with its label, and on a phone
#: its icon only.
STORAGE_BUTTON = "corner_storage"
_BUTTON_WIDE, _BUTTON_ON_A_PHONE = 8.5, 2.5


def storage_button(user: Optional[LoggedInUser]) -> bool:
    """**Data storage**, top right, left of the user's card or alone without the login;
    whether it was clicked.

    A button rather than a link, so the page it opens is a page of this session: what
    the reader picked and ran is still there when they come back. Its style takes it out
    of the page's flow, as the card's does, and widens the room left of the menu for it.
    """
    wide = card_width(user) + _GAP if user else 0.0
    phone = _CARD_ON_A_PHONE + _GAP if user else 0.0
    button = f".st-key-{STORAGE_BUTTON}"
    st.html(
        f"<style>{button}{{position:fixed;top:0.5rem;right:{_MENU_EDGE + _GAP + wide}rem;"
        "z-index:999991;width:auto}"
        f'[data-testid="stMainMenu"]{{margin-left:{wide + _BUTTON_WIDE + 2 * _GAP}rem}}'
        f"@media (max-width:640px){{{button}{{right:{_MENU_EDGE + _GAP + phone}rem}}"
        f"{button} p{{display:none}}"
        f'[data-testid="stMainMenu"]{{margin-left:{phone + _BUTTON_ON_A_PHONE + 2 * _GAP}rem}}}}'
        "</style>")
    return st.button("Data storage", key=STORAGE_BUTTON, type="tertiary",
                     icon=":material/cloud_sync:",
                     help="Your remote storage, and where the workspace's datasets, "
                          "standards and results are.")


def render(*, storage: bool = True) -> bool:
    """Show the logged-in user top right, with a link to log out, and **Data storage**
    left of it when ``storage``; whether Data storage was clicked."""
    user = logged_in_user(_request_headers())
    if user is not None:
        st.markdown(card(user), unsafe_allow_html=True)
    return storage and storage_button(user)
