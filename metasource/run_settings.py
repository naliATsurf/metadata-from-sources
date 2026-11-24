"""The switches and budgets a settings profile can set for each command.

A command's flags are of two kinds. Some are one run's inputs and outputs — the bundle,
the catalog, where to write, which documents, whether to show the working — and stay
flags only. The rest describe how a stage runs — whether its LLM roles run, how many
candidates the router keeps, how many LLM calls go at once — and a profile can set
those, under the command's name::

    route:
      llm: true
      llm_workers: 16

The profile gives the flag's default, so ``--help`` shows it, and a flag given on the
command line still wins for that run: a switch has an ``--no-`` form to turn off what a
profile turned on. Each setting also has an environment variable, the command and the
name in capitals (``ROUTE_LLM_WORKERS``), which wins over the profile. The built-in
defaults are declared here, beside what each setting is.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Union

from metasource.llm_roles import named, roles
from metasource.settings import setting


@dataclass(frozen=True)
class RunSetting:
    """One command setting: its built-in default, the flag it is the default of — none
    for a pipeline's own switch — and what it does in a line."""

    default: Union[bool, int]
    flag: str
    help: str


def _llm_switch(command: str) -> RunSetting:
    """A command's ``--llm``: run its LLM roles, each on its own model. Its help names
    them from the registry, so a role added there is announced here."""
    run = roles(command)
    if len(run) == 1:
        return RunSetting(False, "--llm", f"run the {named(command)}, on its model: "
                                          f"llm.{run[0].key}")
    return RunSetting(
        False, "--llm", f"run the {named(command)}, each on its own model: llm.<role>"
    )


#: Every command setting a profile can hold, by command, then by name.
RUN_SETTINGS: Dict[str, Dict[str, RunSetting]] = {
    "resolve": {
        "llm": _llm_switch("resolve"),
    },
    "route": {
        "llm": _llm_switch("route"),
        "candidates": RunSetting(
            5, "--candidates",
            "ranked candidates BM25 keeps per field; with --llm, only the passages a "
            "field is offered in a bundle too large to read whole",
        ),
        "llm_workers": RunSetting(5, "--llm-workers", "LLM calls issued at once"),
        "llm_batch": RunSetting(
            True, "--llm-batch", "ask the LLM roles about many fields per call, not one"
        ),
    },
    "extract": {
        "llm": _llm_switch("extract"),
    },
    # Not a command's flag: whether a pipeline runs the stage after extraction. The
    # `external-lookup` command runs it whenever it is called.
    "external_lookup": {
        "llm": _llm_switch("external-lookup"),
        "run": RunSetting(
            False, "",
            "run external lookup after extraction: ask the public registries a standard "
            "names about the record, which contacts them",
        ),
    },
}


def env_name(command: str, name: str) -> str:
    """The environment variable a command setting is read from: ``ROUTE_LLM_WORKERS``."""
    return f"{command}_{name}".upper()


def run_setting(command: str, name: str) -> Union[bool, int]:
    """A command setting as configured: the environment, else the profile in force, else
    its built-in default."""
    spec = RUN_SETTINGS[command][name]
    raw = setting(env_name(command, name), command, name)
    if raw is None:
        return spec.default
    return _as(type(spec.default), raw, f"{command}.{name} ({env_name(command, name)})")


def configured_runs() -> Dict[str, Dict[str, Union[bool, int]]]:
    """Every command setting as configured, by command, then by name:
    ``configured_runs()["route"]["llm_workers"]``."""
    return {command: {name: run_setting(command, name) for name in settings}
            for command, settings in RUN_SETTINGS.items()}


def _as(kind: type, raw: object, where: str) -> Union[bool, int]:
    """``raw`` as a ``bool`` or an ``int``: text from the environment is parsed, and a value
    from a profile must already be of the kind."""
    if kind is bool:
        if isinstance(raw, bool):
            return raw
        text = str(raw).strip().lower()
        if isinstance(raw, str) and text in ("true", "1", "yes", "on"):
            return True
        if isinstance(raw, str) and text in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"{where} = {raw!r} is not true or false")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip().lstrip("-").isdigit():
        return int(raw.strip())
    raise ValueError(f"{where} = {raw!r} is not a whole number")
