"""The demo as ``make demo`` runs it on your own computer, whatever a ``.env`` says.

``metasource.config`` loads ``.env`` into the environment. A developer who set a
deployed demo's switch there, a workspace for each session, would otherwise run these
tests as the server runs: every file outside a session's folder refused. And the
data storage a developer saved on their computer is not the tests' to read.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from demo import saved_storage, workspace


def setUpModule() -> None:
    """For a test module to take as its own: the workspace is ``data/``, read in place,
    and saved data storage is kept in a folder of the tests'."""
    folder = Path(unittest.enterModuleContext(tempfile.TemporaryDirectory()))
    unittest.enterModuleContext(mock.patch.dict(os.environ, {
        workspace.PER_SESSION: "",
        saved_storage.KEY: "",
        saved_storage.FOLDER: str(folder / "connections"),
        saved_storage.KEY_FILE: str(folder / "connections.key")}))
