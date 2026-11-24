"""Streamlit entry point for the metadata-from-sources demo.

Holds the page configuration and the navigation, and, when the app runs behind the
login, who is logged in (:mod:`demo.components.login_status`). Pages are plain
``main()`` functions, so each stays runnable on its own and none of them owns app-wide
setup.

Six entries, in a bar across the top. **Pipeline** is the tool itself: a folder of
data in, a metadata record out, with the stages showing as progress rather than as
pages. **Modules**, beside it, is the view for looking inside — a stage at a time, with
every setting it has. **Data explorer**
shows a folder's files as the pipeline reads them, to check they are read as they should
be, **Standard viewer** the fields a standard asks for, and **Tool explorer** the
calculations a field can be answered with. **Result viewer** shows a run's results saved
earlier as tables rather than JSON. The pages built here are registered in :mod:`demo.navigation`, so one can
send you to another without importing this module back.

**Data storage** is apart from them: the page a researcher connects their remote storage
on, and sets the workspace's Datasets, Standards and Results folders
(:mod:`demo.workspace_folders`). It is shown on
its own, the bar hidden, in place of the page the address names: on the first page
after logging in, and from **Data storage** top right, until **Continue**
(:mod:`demo.pages.data_storage`).
"""

import streamlit as st

from demo import navigation, workspace
from demo.components import login_status
from demo.pages import (
    data_explorer, data_storage, modules, pipeline, result_viewer, standard_viewer,
    tool_explorer,
)


# Wide mode still caps the content column, and these pages are tables and forms that
# read better across the full window. Several selectors, because the container's test
# id and class have both been renamed across Streamlit versions and a rule that misses
# is silent.
_PAGE_STYLE = """
<style>
  /* Multiselect chips list what is currently selected — they are not a call to
     action and should not carry the accent colour. Streamlit's own theme variables
     keep this correct in both light and dark mode. */
  [data-testid="stMultiSelect"] [data-baseweb="tag"] {
      background-color: var(--secondary-background-color, #e9ecef) !important;
      color: var(--text-color, inherit) !important;
  }
  [data-testid="stMultiSelect"] [data-baseweb="tag"] svg { fill: currentColor !important; }

  /* Stop is red, wherever it is drawn (demo/components/runner.py keys its container):
     the accent colour is green, and a button that ends a run is not a go. */
  [class*="st-key-stop_button_"] button {
      background-color: #E03131 !important;
      border-color: #E03131 !important;
      color: #fff !important;
  }
  [class*="st-key-stop_button_"] button:hover {
      background-color: #C92A2A !important;
      border-color: #C92A2A !important;
  }

  /* Streamlit's running indicator, top right, with its Stop: hidden on every page. A
     run is stopped with the page's own Stop button, and a page that waits on a remote
     storage says so in a spinner. */
  [data-testid="stStatusWidget"] { display: none !important; }

  /* An image's own fullscreen button, on hover: a PDF page has a Full screen toggle of
     its own, which draws it sharper and keeps the page chooser. A table's toolbar —
     search, download, fullscreen — is kept: it is not in an image's frame. */
  [data-testid="stFullScreenFrame"]:has([data-testid="stImage"]) [data-testid="stElementToolbar"] {
      display: none !important;
  }

  [data-testid="stMainBlockContainer"],
  [data-testid="stAppViewBlockContainer"],
  section.main > div.block-container,
  .block-container {
      max-width: 100% !important;
      padding-left: 3rem !important;
      padding-right: 3rem !important;
      /* Streamlit's default top padding (6rem) leaves room for a sidebar's header.
         With the pages in the top bar, the bar is all there is to clear, and it is
         3.75rem high: less than that slides the first element under it, which reads
         as the top control being cut in half. */
      padding-top: 4.75rem !important;
  }
</style>
"""


def main() -> None:
    """Configure the app, then build the navigation and run the selected page.

    Everything here runs on *every* script run, deliberately. Streamlit re-executes
    the entry script on each interaction but keeps imported modules cached, so
    configuration placed at module level would apply once to the first session in the
    process and silently not at all to any later one.
    """
    st.set_page_config(page_title="Metadata from sources", page_icon="MD", layout="wide")
    st.html(_PAGE_STYLE)

    # The order they are shown in: the tool and the view inside it, then where the data
    # comes from, the pages that read what goes in — the data, the standard and its
    # registries, the calculations — and what came out.
    pages = {
        "pipeline": st.Page(
            pipeline.main, title="Pipeline", icon=":material/play_circle:",
            url_path="pipeline", default=True,
        ),
        "modules": st.Page(
            modules.main, title="Modules", icon=":material/account_tree:",
            url_path="modules",
        ),
        "explorer": st.Page(
            data_explorer.main, title=data_explorer.TITLE, icon=":material/folder_open:",
            url_path="explorer",
        ),
        "standards": st.Page(
            standard_viewer.main, title=standard_viewer.TITLE, icon=":material/checklist:",
            url_path="standards",
        ),
        "tools": st.Page(
            tool_explorer.main, title=tool_explorer.TITLE, icon=":material/calculate:",
            url_path="tools",
        ),
        "results": st.Page(
            result_viewer.main, title=result_viewer.TITLE, icon=":material/fact_check:",
            url_path="results",
        ),
    }
    navigation.register(**pages)
    if login_status.logging_out():
        workspace.delete_on_log_out()
        login_status.forget_seen()
        login_status.leave()
        return
    workspace.on_page_load()
    if login_status.first_after_log_in(3600 * workspace.idle_hours()):
        data_storage.open_page()
    if login_status.render(storage=not data_storage.is_open()):
        data_storage.open_page()
    if data_storage.is_open():
        # Data storage on its own, the bar hidden, in place of the page the address
        # names: Continue closes it, and that page is back as it was.
        page = st.navigation(list(pages.values()), position="hidden")
        data_storage.main(back_to=page.title)
        return
    st.navigation(list(pages.values()), position="top").run()


if __name__ == "__main__":
    main()
