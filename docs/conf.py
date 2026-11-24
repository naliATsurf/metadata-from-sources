# docs/conf.py

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent / "_ext"))

project = "Metadata from sources"
# author = "Your Name"

master_doc = "index"
source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

extensions = [
    "autoapi.extension",
    "sphinx.ext.intersphinx",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "myst_parser",
    "sphinx_copybutton",
    "promptdocs",  # generates reference/prompts.md from the live prompt templates
    "clidocs",     # generates reference/cli.md from the live CLI parsers
    "settingsdocs",  # generates reference/settings.md from the live setting definitions
]

autoapi_type = "python"
autoapi_dirs = [str(ROOT / "metasource"), str(ROOT / "demo")]
autoapi_root = "reference/api"
autoapi_keep_files = False
autoapi_options = [
    "members",
    "show-module-summary",
    "imported-members",
]

# Generate `#slug` anchors for h1-h3 so pages can link to their own sections.
myst_heading_anchors = 3

# The flowcharts in the notes are ```mermaid fences: GitHub and the IDE render them, and
# Sphinx has no lexer for them, so it would warn on every build. The block still shows,
# as plain text.
suppress_warnings = ["misc.highlighting_failure"]

# The prompt reference renders the templates' own ```json examples, which use
# ellipses and so aren't valid JSON. Pygments falls back to relaxed lexing and
# renders them fine; the warning is noise.
suppress_warnings = ["misc.highlighting_failure"]

napoleon_google_docstring = True
napoleon_numpy_docstring = False

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}

html_theme = "pydata_sphinx_theme"

html_theme_options = {
    "show_toc_level": 2,
    "navigation_with_keys": True,
    "show_prev_next": False,
}

templates_path = ["_templates"]
# Dated working logs are kept locally and not published.
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store", "development/logs"]


# The public repository is published without docs/development: the project is developed
# in a private one, whose notes and plans stay there. Without the folder, the index
# leaves out its Development entry rather than link to nothing.
DEVELOPMENT = Path(__file__).parent / "development"


def _index_without_development(app, docname, source):
    if docname == "index" and not DEVELOPMENT.is_dir():
        source[0] = "\n".join(line for line in source[0].splitlines()
                              if "development/index" not in line)


def setup(app):
    app.connect("source-read", _index_without_development)
