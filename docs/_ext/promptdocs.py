"""Sphinx extension: generate the prompt reference page from the live sources.

Every prompt in this repo belongs to a single-call role registered in
``metasource/llm_roles.py``: one prompt, no tools, an answer code referees. The registry
holds each role's question, model settings and referee; the prompt itself is
imported live from the module that sends it. This extension writes them all to
``docs/reference/prompts.md`` at build time so the page cannot drift.
"""

from __future__ import annotations

from pathlib import Path
from string import Formatter

DOCS = Path(__file__).resolve().parents[1]
ROOT = DOCS.parent
OUTPUT = DOCS / "reference" / "prompts.md"


# --------------------------------------------------------------------------
# shared helpers
# --------------------------------------------------------------------------

def _assert_renderable(name: str, role: str, text: str) -> None:
    """Fail the build if a prompt contains markup that mangles the page.

    Message bodies are emitted as live markdown, so a heading added to a
    prompt would silently show up in the page's table of contents.
    """
    offenders = [line for line in text.splitlines() if line.lstrip().startswith("#")]
    if offenders:
        raise ValueError(
            f"{name} ({role} message) contains a markdown heading, which would "
            f"leak into the docs table of contents: {offenders[0]!r}. Reword it "
            f"as bold text, or switch this page back to literal blocks."
        )


def _section(name: str, messages, *, subtitle="", note="", variables=None) -> str:
    """Render one prompt: heading, provenance, placeholders, message bodies.

    Prompts sit at ``h3`` under their group's ``h2``; message bodies at ``h4``.
    """
    out = [f"### `{name}`", ""]
    if subtitle:
        out += [subtitle, ""]
    if note:
        out += [note, ""]

    if variables is not None:
        out += ["**Placeholders**", ""]
        out += [f"- `{{{v}}}`" for v in sorted(variables)] if variables else ["*(none)*"]
        out += [""]

    for role, text in messages:
        _assert_renderable(name, role, text)
        out += [f"#### {role.capitalize()} message", "", text, ""]
    return "\n".join(out)


def _format_fields(template: str) -> list[str]:
    """The ``str.format`` fields of a template — not the JSON braces it escapes."""
    return sorted({name for _, name, _, _ in Formatter().parse(template) if name})


# --------------------------------------------------------------------------
# single-call roles
# --------------------------------------------------------------------------

def _single_call_sections() -> list[str]:
    """Document every role in ``metasource/llm_roles.py``: what it decides, and its prompt."""
    from metasource.llm_roles import ROLES

    out = [
        "## Single-call roles",
        "",
        "One call, a fixed prompt, no tools, and an answer code checks before anything "
        "uses it. Registered in `metasource/llm_roles.py`, which is also where each role's "
        "referee is stated. Each role runs on a model of its own, set under its key: "
        "`llm.<role>` in a settings profile, `LLM_MODEL_<ROLE>` and so on in the "
        "environment.",
        "",
        "| Role | Stage | Decides | Model setting | Implemented by |",
        "|---|---|---|---|---|",
    ]
    out += [
        f"| `{r.key}` | {r.stage} | {r.decides} | `llm.{r.key}` | "
        f"`{r.implemented_by}` |"
        for r in ROLES
    ]
    out.append("")
    for role in ROLES:
        # The templates keep the ``{{``/``}}`` escaping ``str.format`` needs; undo it
        # so the page shows what the model actually receives.
        text = role.prompt.replace("{{", "{").replace("}}", "}")
        out.append(_section(
            role.key,
            [("prompt", text)],
            subtitle=f"**{role.title}** — {role.decides}",
            note=f"**Calls:** {role.calls}\n\n**Checked:** {role.checked}",
            variables=_format_fields(role.prompt),
        ))
    return out


# --------------------------------------------------------------------------

def generate(app=None):
    """Write ``docs/reference/prompts.md`` from the roles registered in ``metasource/llm_roles.py``."""
    page = [
        "# Prompt reference",
        "",
        "*Generated at build time from the roles registered in `metasource/llm_roles.py`. "
        "Do not edit this page by hand -- edit the prompts and rebuild.*",
        "",
    ]
    page += _single_call_sections()

    OUTPUT.write_text("\n".join(page))


def setup(app):
    app.connect("builder-inited", generate)
    return {"parallel_read_safe": True, "version": "0.1"}


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(ROOT))
    generate()
    print(f"wrote {OUTPUT}")
