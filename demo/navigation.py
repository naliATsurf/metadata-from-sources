"""The app's pages, by name, so one page can send you to another.

`st.switch_page` needs the page *object* `st.navigation` was built with, and the
pages are built in :mod:`demo.app`, which imports the page modules — so a page that
imported the app back would close the loop. This tiny registry is the way out: the app
registers what it built, and a page looks the destination up by name.

Nothing here knows what a page is; the registry is empty until an app builds one, and
:func:`go_to` then does nothing. That is what lets a page be rendered on its own, in a
test or with `streamlit run`, without a navigation around it.
"""

from __future__ import annotations

from typing import Any, Dict

import streamlit as st

#: Name -> the ``st.Page`` the app built, filled in by :func:`register`.
PAGES: Dict[str, Any] = {}


def register(**pages: Any) -> None:
    """Record the pages an app's navigation was built with."""
    PAGES.update(pages)


def go_to(name: str) -> None:
    """Switch to a registered page, or do nothing when there is no navigation."""
    page = PAGES.get(name)
    if page is not None:
        st.switch_page(page)
