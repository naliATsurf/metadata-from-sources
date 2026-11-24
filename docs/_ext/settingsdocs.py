"""Sphinx extension: generate the settings reference from the live definitions.

Every setting a profile can hold is declared once in code: the LLM roles, each a model
setting, in :mod:`metasource.llm_roles`, the thresholds as fields of
:class:`metasource.thresholds.Thresholds`, and the command settings in
:mod:`metasource.run_settings`, each with its label, default and help. This
page is read off those, so a setting added to the code documents itself, and one renamed
cannot leave a stale entry behind.

The page is written at build time to ``docs/reference/settings.md`` and is not checked in.
"""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).resolve().parents[1]
ROOT = DOCS.parent
OUTPUT = DOCS / "reference" / "settings.md"


def _model_sections() -> list[str]:
    """Where the models are served, the global model, then one section per LLM role,
    grouped by the stage whose ``--llm`` runs it."""
    from metasource.llm_roles import STAGES, roles

    lines = [
        "## Where the models are served",
        "",
        "Any OpenAI-compatible endpoint: a self-hosted server such as vLLM, TGI, Ollama "
        "or llama.cpp, or a hosted service. These live in `.env`, never in a profile: an "
        "endpoint belongs to a machine, and a key is a secret.",
        "",
        "| Variable | What it is |",
        "|---|---|",
        "| `LLM_ENDPOINT_<NAME>_URL` | an endpoint's base URL, under a name of your "
        "choosing, which a profile picks by name: `LLM_ENDPOINT_LOCAL_URL` defines the "
        "endpoint named `local`, e.g. `http://localhost:8000/v1` |",
        "| `LLM_ENDPOINT_<NAME>_KEY` | its key, if it asks for one; sent only to it |",
        "| `LLM_ENABLE_THINKING` | `true` or `false`, sent as the chat template's "
        "`enable_thinking` for reasoning models served by vLLM or SGLang; unset, nothing "
        "is sent |",
        "",
        "## Models",
        "",
        "Each LLM role runs on a model of its own, set under its key. A role's own "
        "setting beats the global one, and for each setting the variable beats the "
        "profile. The role's flags on the command that runs it beat both, for that run.",
        "",
        "| Setting | Variable | Default |",
        "|---|---|---|",
        "| `llm.endpoint` | `LLM_ENDPOINT` | none: an endpoint is named, not assumed |",
        "| `llm.model` | `LLM_MODEL` | none: a model is named, not assumed |",
        "",
    ]
    for command, stage in STAGES.items():
        noun = "role" if len(roles(command)) == 1 else "roles"
        lines += [f"### {stage}: the {noun} `metasource {command} --llm` runs", ""]
        for r in roles(command):
            key, flag = f"llm.{r.key}", f"--{r.key.replace('_', '-')}"
            lines += [
                f"#### `{key}` — {r.title}",
                "",
                f"{r.decides} {r.wants}",
                "",
                "| Setting | Variable | Flag | Default |",
                "|---|---|---|---|",
                f"| `{key}.endpoint` | `{r.variable('endpoint')}` | `{flag}-endpoint` "
                "| `llm.endpoint` |",
                f"| `{key}.model` | `{r.variable('model')}` | `{flag}-model` | `llm.model` |",
                f"| `{key}.temperature` | `{r.variable('temperature')}` | "
                f"`{flag}-temperature` | `{r.temperature}` |",
                "",
            ]
    return lines


def _threshold_sections() -> list[str]:
    """One section per stage, one entry per threshold, with its help."""
    from metasource.thresholds import CATALOG, EXTRACT, ROUTER, env_name, specs

    lines = [
        "## Thresholds",
        "",
        "The numbers the pipeline decides by. Each is set under `thresholds:` in a "
        "profile, or by its variable, and shows in the app's settings panel.",
        "",
    ]
    for stage in (CATALOG, ROUTER, EXTRACT):
        lines += [f"### {stage}", ""]
        for spec in specs(stage):
            lines += [
                f"#### `thresholds.{spec.name}` — {spec.metadata['label']}",
                "",
                f"`{env_name(spec.name)}` · default `{spec.default}` · "
                f"at least `{spec.metadata['min']}`",
                "",
                spec.metadata["help"],
                "",
            ]
    return lines


def _run_setting_sections() -> list[str]:
    """Each command's switches and budgets: the defaults of its flags."""
    from metasource.run_settings import RUN_SETTINGS, env_name

    def shown(value):
        return str(value).lower() if isinstance(value, bool) else value

    lines = [
        "## Command settings",
        "",
        "The switches and budgets that describe how a stage runs, set under the command's "
        "name. Each is the default of a flag: the flag given on the command line still "
        "wins for that run, and a switch has a `--no-` form to turn off what a profile "
        "turned on. A run's inputs and outputs — the bundle, the catalog, where to write, "
        "which documents, `--debug` — stay flags only. `external_lookup.run` is no "
        "command's flag: it says whether a pipeline, such as the app's Pipeline page, "
        "runs the external lookup after extraction.",
        "",
    ]
    for command, known in RUN_SETTINGS.items():
        lines += [
            f"### `{command}`",
            "",
            "| Setting | Variable | Flag | Default | What it does |",
            "|---|---|---|---|---|",
        ]
        lines += [
            f"| `{command}.{name}` | `{env_name(command, name)}` | "
            f"{f'`{spec.flag}`' if spec.flag else '—'} | "
            f"`{shown(spec.default)}` | {spec.help} |"
            for name, spec in known.items()
        ]
        lines.append("")
    return lines


def _page() -> list[str]:
    from metasource.settings import ENV_VAR

    return [
        "# Settings reference",
        "",
        "*Generated at build time from `metasource/llm_roles.py`, "
        "`metasource/run_settings.py` and `metasource/thresholds.py`. Do not edit this "
        "page by hand — edit the code and rebuild.*",
        "",
        "Every setting a settings profile can hold, with the environment variable that "
        "stands for it and wins over the profile when set. How a profile is chosen, and "
        "what belongs in `.env` instead, is in the [settings guide](../guides/settings.md). "
        "`settings/template.yaml` lists the same settings at their defaults, ready to copy.",
        "",
        "## The profile",
        "",
        "| Chosen by | Variable | Default |",
        "|---|---|---|",
        f"| `--settings PROFILE` on `resolve`, `route`, `extract` and the eval | `{ENV_VAR}` "
        "| `settings/default.yaml`, when it exists |",
        "",
        *_model_sections(),
        *_run_setting_sections(),
        *_threshold_sections(),
    ]


def generate(app=None):
    """Write ``docs/reference/settings.md`` from the live definitions."""
    OUTPUT.write_text("\n".join(_page()))


def setup(app):
    app.connect("builder-inited", generate)
    return {"parallel_read_safe": True, "version": "0.1"}


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(ROOT))
    generate()
    print(f"wrote {OUTPUT}")
