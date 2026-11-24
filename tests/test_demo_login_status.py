"""The top right corner shows the logged-in user behind the login, and nothing without it."""

import os
import sys
import unittest
from unittest import mock

from streamlit.testing.v1 import AppTest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from local_demo import setUpModule  # noqa: F401,E402 — data/, and connections kept aside

from demo.components import login_status
from demo.components.login_status import (AVATAR_COLOURS, LOG_OUT_LINK, LOG_OUT_URL, NAME_CHARS,
                                          LoggedInUser, card_width, logged_in_user)

BEHIND_THE_LOGIN = {
    "X-Authentik-Username": "nali",
    "X-Authentik-Name": "Na Li",
    "X-Authentik-Email": "nali@example.org",
}


def _login_status():
    from demo.components import login_status

    login_status.render()


def _whole_app():
    from demo.app import main

    main()


class LoggedInUserTest(unittest.TestCase):
    def test_the_login_names_the_user(self):
        self.assertEqual(logged_in_user(BEHIND_THE_LOGIN),
                         LoggedInUser(username="nali", name="Na Li", email="nali@example.org"))

    def test_header_names_are_read_in_any_case(self):
        lower = {key.lower(): value for key, value in BEHIND_THE_LOGIN.items()}
        self.assertEqual(logged_in_user(lower).name, "Na Li")

    def test_without_the_login_there_is_no_user(self):
        self.assertIsNone(logged_in_user({}))
        self.assertIsNone(logged_in_user({"X-Authentik-Username": "  "}))
        self.assertIsNone(logged_in_user({"Host": "localhost:8501"}))

    def test_a_user_without_a_name_goes_by_the_username(self):
        user = logged_in_user({"X-Authentik-Username": "nali"})
        self.assertEqual((user.name, user.email), ("nali", ""))

    def test_initials_are_the_first_and_last_word(self):
        for name, initials in (("Na Li", "NL"), ("authentik Default Admin", "AA"), ("nali", "N")):
            self.assertEqual(LoggedInUser("u", name, "").initials, initials)

    def test_the_card_grows_with_the_name_up_to_a_limit(self):
        width = lambda name: card_width(LoggedInUser("u", name, ""))  # noqa: E731
        self.assertLess(width("Na Li"), width("Na Li-Verhoeven"))
        self.assertEqual(width("x" * NAME_CHARS), width("x" * (NAME_CHARS * 3)))

    def test_a_user_keeps_one_colour(self):
        colour = LoggedInUser("nali", "Na Li", "").colour
        self.assertIn(colour, AVATAR_COLOURS)
        self.assertEqual(colour, LoggedInUser("nali", "Someone Else", "").colour)


class CornerTest(unittest.TestCase):
    def run_corner(self, headers):
        with mock.patch.object(login_status, "_request_headers", return_value=headers):
            at = AppTest.from_function(_login_status).run()
        self.assertFalse(at.exception)
        self.assertFalse(at.sidebar.markdown, "it belongs top right, not in the sidebar")
        return [block.value for block in at.markdown]

    def test_without_the_login_nothing_is_shown(self):
        self.assertEqual(self.run_corner({}), [])

    def test_behind_the_login_it_names_the_user_and_links_to_logging_out(self):
        [block] = self.run_corner(BEHIND_THE_LOGIN)
        for shown in ('class="login-status"', "position:fixed", ">NL<", 'stMainMenu',
                      'title="nali@example.org">Na Li<', "Log out"):
            self.assertIn(shown, block)
        self.assertIn(f'href="{LOG_OUT_LINK}" target="_self"', block)

    def test_the_app_without_the_login_runs_as_before(self):
        """As `make demo` runs it: no headers, and nothing about accounts anywhere."""
        at = AppTest.from_function(_whole_app, default_timeout=60).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertTrue(at.button, "the landing page did not render")
        text = [block.value for block in [*at.sidebar.markdown, *at.markdown]]
        self.assertFalse([t for t in text if "login-status" in t or LOG_OUT_LINK in t])

    def test_logging_out_goes_through_the_app_then_on_to_the_sign_out(self):
        def page():
            import streamlit as st
            from demo.components import login_status

            if login_status.logging_out():
                login_status.leave()
            else:
                st.write("still here")

        for headers, param, leaves in ((BEHIND_THE_LOGIN, "1", True),
                                       (BEHIND_THE_LOGIN, None, False),
                                       ({}, "1", False)):
            with self.subTest(logged_in=bool(headers), param=param), \
                    mock.patch.object(login_status, "_request_headers", return_value=headers):
                at = AppTest.from_function(page)
                if param:
                    at.query_params["log_out"] = param
                at.run()
                self.assertFalse(at.exception)
                sent_on = [h.proto.body for h in at.get("html")]
                self.assertEqual(bool(sent_on), leaves)
                if leaves:
                    self.assertIn(f"window.location.replace('{LOG_OUT_URL}')", sent_on[0])

    def test_a_name_or_email_cannot_bring_markup_of_its_own(self):
        [block] = self.run_corner({**BEHIND_THE_LOGIN, "X-Authentik-Name": "<img src=x onerror=alert(1)>",
                                    "X-Authentik-Email": '"><script>x()</script>'})
        self.assertNotIn("<img", block)
        self.assertNotIn("<script", block)
        self.assertIn("&lt;img", block)


class FirstAfterLogInTest(unittest.TestCase):
    """The first page after logging in is told apart from a reload or another tab."""

    def setUp(self):
        self.enterContext(mock.patch.dict(login_status._LAST_SEEN, clear=True))

    def ask(self, headers=BEHIND_THE_LOGIN, now=1000.0, *, also_ask=False):
        def page(now, again):
            import streamlit as st
            from demo.components import login_status

            st.session_state["first"] = login_status.first_after_log_in(3600, now=now)
            if again:
                st.session_state["again"] = login_status.first_after_log_in(3600, now=now)

        with mock.patch.object(login_status, "_request_headers", return_value=headers):
            at = AppTest.from_function(page, args=(now, also_ask)).run()
        self.assertFalse(at.exception)
        return at.session_state

    def test_a_user_s_first_session_is_and_a_reload_soon_after_is_not(self):
        asked = self.ask(also_ask=True)
        self.assertTrue(asked["first"])
        self.assertFalse(asked["again"], "a later run of the same session")
        self.assertFalse(self.ask(now=1500.0)["first"], "a reload or another tab")
        self.assertTrue(self.ask(now=1500.0 + 3601)["first"], "back after the idle time")

    def test_after_logging_out_the_next_session_is_the_first_again(self):
        def log_out():
            from demo.components import login_status

            login_status.forget_seen()

        self.ask()
        with mock.patch.object(login_status, "_request_headers", return_value=BEHIND_THE_LOGIN):
            AppTest.from_function(log_out).run()
        self.assertTrue(self.ask(now=1001.0)["first"])

    def test_without_the_login_it_never_is(self):
        self.assertFalse(self.ask(headers={})["first"])


class DataStorageOnItsOwnTest(unittest.TestCase):
    """Data storage is a page of its own: opened after logging in and from the corner,
    with none of the app's pages in the bar, and left with Continue."""

    def setUp(self):
        from demo import workspace

        self.enterContext(mock.patch.dict(login_status._LAST_SEEN, clear=True))
        self.enterContext(mock.patch.dict(os.environ, {workspace.PER_SESSION: "",
                                                       "METASOURCE_NEXTCLOUD_HOSTS": ""}))

    def app(self, headers):
        self.enterContext(mock.patch.object(login_status, "_request_headers",
                                            return_value=headers))
        at = AppTest.from_function(_whole_app, default_timeout=60).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    @staticmethod
    def on_storage(at):
        return any(t.value == "Data storage" for t in at.title)

    def test_after_logging_in_data_storage_opens_first_and_continue_leaves_it(self):
        at = self.app(BEHIND_THE_LOGIN)
        self.assertTrue(self.on_storage(at))
        self.assertFalse([b for b in at.button if b.key == login_status.STORAGE_BUTTON])
        at.button(key="storage.continue").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertFalse(self.on_storage(at))
        self.assertTrue([s for s in at.selectbox if s.label == "Standard"], "on the Pipeline")

        at.button(key=login_status.STORAGE_BUTTON).click().run()
        self.assertTrue(self.on_storage(at))
        self.assertEqual(at.button(key="storage.continue").label, "Continue to Pipeline")

    def test_without_the_login_the_app_opens_on_the_pipeline_and_the_corner_opens_it(self):
        at = self.app({})
        self.assertFalse(self.on_storage(at))
        at.button(key=login_status.STORAGE_BUTTON).click().run()
        self.assertTrue(self.on_storage(at))


if __name__ == "__main__":
    unittest.main()
