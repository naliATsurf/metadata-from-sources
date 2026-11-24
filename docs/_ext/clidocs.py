"""Sphinx extension: generate the CLI reference from the live parsers.

Every command in :mod:`metasource.cli` exposes ``build_parser()``, so the reference is read off
the same objects the terminal parses with — usage line, option groups, defaults, choices,
help. A flag added to a command documents itself; a flag renamed cannot leave a stale
entry behind, which is what a hand-written reference always ends up doing.

The page is written at build time to ``docs/reference/cli.md`` and is not checked in.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1]
ROOT = DOCS.parent
OUTPUT = DOCS / "reference" / "cli.md"

#: Where each command's defaults come from when a flag is left alone.
DEFAULT_NOTES = {
    "settings": "`METASOURCE_SETTINGS`, else `settings/default.yaml`",
}


def _role_field(dest: str):
    """The LLM role and the model field a flag sets — ``column_matcher_model`` is the
    column matcher's model — or None for any other flag."""
    from metasource.llm_roles import MODEL_FIELDS, ROLES

    for r in ROLES:
        for field in MODEL_FIELDS:
            if dest == f"{r.key}_{field}":
                return r, field
    return None


def _model_default(r, field: str) -> str:
    """Where a role's model flag defaults from: its own setting, else the global one."""
    own = f"`llm.{r.key}.{field}`"
    if field == "endpoint":
        return f"{own}, else `llm.endpoint`"
    if field == "model":
        return f"{own}, else `llm.model`"
    return f"{own}, else `{r.temperature}`"


def _flags(action: argparse.Action) -> str:
    """How the option is spelled, with its metavar — ``--bundle BUNDLE``."""
    if not action.option_strings:
        return f"`{action.metavar or action.dest}`"
    spelling = ", ".join(f"`{option}`" for option in action.option_strings)
    if action.nargs == 0 or isinstance(action, argparse._StoreConstAction):
        return spelling
    metavar = action.metavar or action.dest.upper()
    return f"{spelling} `{metavar}`"


def _run_setting_notes(command: str) -> dict:
    """Where the defaults of ``command``'s switches and budgets come from: the profile
    key, else the built-in default — never the value on the machine the docs are built on."""
    from metasource.run_settings import RUN_SETTINGS

    def shown(value):
        return str(value).lower() if isinstance(value, bool) else value

    return {
        name: f"`{command}.{name}`, else `{shown(spec.default)}`"
        for name, spec in RUN_SETTINGS.get(command, {}).items()
    }


def _default(action: argparse.Action, command: str) -> str:
    """What happens when the flag is left out."""
    if action.dest in DEFAULT_NOTES:
        return DEFAULT_NOTES[action.dest]
    role_field = _role_field(action.dest)
    if role_field:
        return _model_default(*role_field)
    run_notes = _run_setting_notes(command)
    if action.dest in run_notes:
        return run_notes[action.dest]
    if action.required:
        return "**required**"
    if action.default in (None, False, [], ()):
        return "—"
    if isinstance(action.default, Path):
        try:
            return f"`{action.default.relative_to(ROOT)}`"
        except ValueError:
            return f"`{action.default}`"
    return f"`{action.default}`"


#: The note for an endpoint flag, whose choices come from the machine the docs are
#: built on, which the page must not publish.
ENDPOINT_NOTE = "a name `.env` defines as `LLM_ENDPOINT_<NAME>_URL`"


def _notes(action: argparse.Action) -> str:
    """What the reader cannot see from the flag alone: repeatable, choices, type."""
    role_field = _role_field(action.dest)
    if role_field and role_field[1] == "endpoint":
        return ENDPOINT_NOTE
    notes = []
    if isinstance(action, argparse._AppendAction):
        notes.append("repeatable")
    if action.choices:
        notes.append("one of " + ", ".join(f"`{choice}`" for choice in sorted(map(str, action.choices))))
    elif action.nargs == 0 or isinstance(action, argparse._StoreConstAction):
        notes.append("flag")
    elif action.type is not None:
        notes.append(getattr(action.type, "__name__", str(action.type)))
    return " · ".join(notes)


def _group_sections(parser: argparse.ArgumentParser, command: str) -> list[str]:
    """One table per option group, in the order the command declares them."""
    out: list[str] = []
    for group in parser._action_groups:
        actions = [a for a in group._group_actions if not isinstance(a, argparse._HelpAction)]
        if not actions:
            continue
        title = group.title if group.title[:1].isupper() else group.title.capitalize()
        out += [f"#### {title}", ""]
        if group.description:
            out += [group.description, ""]
        out += ["| Option | Default | Notes | Does |", "|---|---|---|---|"]
        for action in actions:
            # The Default column already says where a default comes from, so drop the
            # "(default: …)" and "(set in a profile as …)" the help repeats for the
            # terminal — the value in them is machine-specific anyway.
            help_text = " ".join((action.help or "").split()).replace("|", "\\|")
            help_text = re.sub(r"\s*\((?:default:|set in a profile as )[^)]*\)", "", help_text)
            out.append(
                f"| {_flags(action)} | {_default(action, command)} | {_notes(action) or '—'} | {help_text} |"
            )
        out.append("")
    return out


def _summary(module) -> str:
    """The command's one-line purpose, from its module docstring."""
    line = (module.__doc__ or "").splitlines()[0].split("—", 1)[-1].strip()
    return line[:1].upper() + line[1:]


def _command_section(name: str, module) -> list[str]:
    parser = module.build_parser()
    summary = _summary(module)
    usage = " ".join(parser.format_usage().replace("usage: ", "").split())
    return [
        f"### `{name}`",
        "",
        summary,
        "",
        "```text",
        usage,
        "```",
        "",
        *_group_sections(parser, name),
    ]


def generate(app=None):
    """Write ``docs/reference/cli.md`` from every command's parser."""
    from metasource.cli import COMMANDS

    page = [
        "# CLI reference",
        "",
        "*Generated at build time from the parsers in `metasource/cli/`. Do not edit this page "
        "by hand — edit the command and rebuild.*",
        "",
        "```text",
        "metasource <command> [options]",
        "```",
        "",
        "Run it as `metasource …` with the virtual environment active (`source .venv/bin/activate`), or "
        "as `uv run metasource …` without. For what the commands are *for*, see the "
        "[command line guide](../guides/cli.md).",
        "",
        "| Command | Does |",
        "|---|---|",
    ]
    page += [f"| [`{name}`](#{name}) | {_summary(module)} |" for name, module in COMMANDS.items()]
    page.append("")
    page.append("## Commands")
    page.append("")
    for name, module in COMMANDS.items():
        page += _command_section(name, module)

    page += [
        "## Where a default comes from",
        "",
        "`--llm` runs a command's LLM roles, and each role has a group of model "
        "options of its own — `--column-matcher-model` and so on — defaulting to that "
        "role's setting in the settings profile, `llm.<role>`, else the global "
        "`llm.endpoint` and `llm.model`. Each has an environment variable, "
        "`LLM_MODEL_COLUMN_MATCHER` and so on, which wins over the profile. An endpoint "
        "is one `.env` defines by name, as `LLM_ENDPOINT_<NAME>_URL`. "
        "The roles are listed in the [Prompt reference](prompts.md). "
        "`--settings` picks the profile before "
        "the defaults are read, so `--help` and the app's form show what a run would "
        "actually use, and an override is visibly an override.",
        "",
        "Numbers the pipeline decides by (passage sizes, batch sizes, sampling) are not "
        "flags: they are thresholds, settable under `thresholds:` in a settings profile, "
        "as `THRESHOLD_<NAME>` in `.env`, or in the app's settings panel. Every one is "
        "described in the [Settings reference](settings.md).",
        "",
    ]
    OUTPUT.write_text("\n".join(page))


def setup(app):
    app.connect("builder-inited", generate)
    return {"parallel_read_safe": True, "version": "0.1"}


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(ROOT))
    generate()
    print(f"wrote {OUTPUT}")
