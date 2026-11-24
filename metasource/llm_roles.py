"""Every single-call LLM role in the pipeline, named in one place.

A **role** here is one call with a fixed prompt: no tools, no memory, no say over what
runs next. It is asked a narrow question, answers in JSON, and code referees the answer
before anything downstream uses it — a model proposes, code disposes. Every LLM call in
the pipeline is one of these roles.

This registry is the one source of truth about them. Each role is also a model setting,
under its own key: ``llm.<key>`` in a settings profile, ``LLM_<FIELD>_<KEY>`` in the
environment, ``--<key>-endpoint``, ``--<key>-model`` and ``--<key>-temperature`` on the
command that runs it, and a row in the app's settings panel — all read from here, so a
role cannot be added, renamed or described in one place and not the others. Also:

- the generated prompt reference (``docs/_ext/promptdocs.py``) publishes every prompt,
  so a prompt cannot drift from its documentation;
- a test fails when an LLM-backed class in the pipeline is missing from it, so a new
  role cannot be added invisibly.

A command's ``--llm`` switch runs every role of that command: they work together (the
tool matcher's tools run on what the column matcher picks), so they are switched on
together, while each runs on a model of its own.

The prompt text itself stays next to the code that parses and referees it: a prompt read
apart from its referee is half the contract. What lives here is the pointer to it,
resolved when asked for — this module imports nothing from the pipeline, so the settings
can read it without loading the pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from typing import Tuple

#: The commands that run a model, in pipeline order, and the stage each one is.
STAGES = {
    "resolve": "Catalog resolution",
    "route": "Field routing",
    "extract": "Extraction",
    "external-lookup": "External lookup",
}

#: What each role's model setting holds. ``endpoint`` is a name: the endpoint's URL and
#: key are defined in ``.env``.
MODEL_FIELDS = ("endpoint", "model", "temperature")


@dataclass(frozen=True)
class Role:
    """One LLM role: what it is asked, what answers it, and what checks the answer."""

    key: str                # its name everywhere: llm.<key>, LLM_MODEL_<KEY>, --<key>-model
    title: str
    command: str            # the command whose --llm switch runs it: a key of STAGES
    decides: str            # the question it answers, in one sentence
    wants: str              # what model it wants, for whoever chooses one
    implemented_by: str     # the class that makes the call
    calls: str              # how the calls are shaped — what one call covers
    checked: str            # what code does with the answer before anything uses it
    prompt_at: str          # where its prompt template lives: ``module.CONSTANT``
    temperature: float = 0.0

    @property
    def stage(self) -> str:
        """The stage it belongs to, as the docs and the app name it."""
        return STAGES[self.command]

    @property
    def prompt(self) -> str:
        """The live template, as sent (with its ``{placeholders}``)."""
        module, _, name = self.prompt_at.rpartition(".")
        return getattr(import_module(module), name)

    def variable(self, field: str) -> str:
        """The environment variable for one of its :data:`MODEL_FIELDS`:
        ``LLM_MODEL_COLUMN_MATCHER``."""
        return f"LLM_{field.upper()}_{self.key.upper()}"


ROLES: Tuple[Role, ...] = (
    Role(
        key="prose_reader",
        title="Prose reader",
        command="resolve",
        decides="What a document says a column means, for columns no codebook explains.",
        wants="It copies definitions a document states, so a mid-sized model does.",
        implemented_by="metasource.router.catalog.prose.LLMProseReader",
        calls=(
            "One per passage, asked about every unexplained column at once. A licence "
            "file is not read: it describes no column."
        ),
        checked=(
            "The quote must be found in the document or the read is graded low and "
            "flagged; the column's value profile can refute the claim; a column the "
            "answer omits abstains."
        ),
        prompt_at="metasource.router.catalog.prose.PROSE_READER_PROMPT",
    ),
    Role(
        key="claim_comparer",
        title="Claim comparer",
        command="resolve",
        decides="Which of a column's differently worded descriptions mean the same thing.",
        wants="It compares short descriptions, so a small model is usually enough.",
        implemented_by="metasource.router.catalog.claims.LLMClaimComparer",
        calls="One per bundle, covering every column whose claims differ.",
        checked=(
            "An answer that is not a partition of that column's claims falls back to "
            "identical wording, so in doubt claims disagree rather than corroborate."
        ),
        prompt_at="metasource.router.catalog.claims.CLAIM_COMPARER_PROMPT",
    ),
    Role(
        key="claim_arbiter",
        title="Claim arbiter",
        command="resolve",
        decides=(
            "Which of a column's disagreeing descriptions says what it holds, when its "
            "sources are equally backed."
        ),
        wants=(
            "It weighs a few claims against their sentences and the column's values: a "
            "mid-sized model does."
        ),
        implemented_by="metasource.router.catalog.claims.LLMClaimArbiter",
        calls=(
            "One for every column left contested, split when they exceed "
            "`catalog_arbiter_call_max_chars`. None when nothing is contested."
        ),
        checked=(
            "A decision must be choose, same or undecided, and its claim one still in "
            "contention: not refuted by the column's values. A low-confidence answer is "
            "not acted on, and a column without a usable answer stays contested, saying "
            "why."
        ),
        prompt_at="metasource.router.catalog.claims.CLAIM_ARBITER_PROMPT",
    ),
    Role(
        key="tool_matcher",
        title="Tool matcher",
        command="route",
        decides="Which schema fields a tool computes, seeing the tools but no data.",
        wants="Its answers are cached per standard, so a strong model costs little.",
        implemented_by="metasource.router.tool_matcher.LLMToolMatcher",
        calls=(
            "Fields in even groups of at most `router_max_fields_per_call`. Answers are "
            "cached on disk, so a standard costs calls on its first bundle only."
        ),
        checked=(
            "A tool it names that was not shown is discarded; the table and columns the "
            "tool needs come from the column matcher, and a tool left missing one does "
            "not run."
        ),
        prompt_at="metasource.router.tool_matcher.PROMPT",
    ),
    Role(
        key="column_matcher",
        title="Column matcher",
        command="route",
        decides=(
            "Which column answers each field — by its values, or by its description for a "
            "field asking about the column, such as its unit — and which table or column "
            "each chosen tool's argument takes."
        ),
        wants=(
            "It weighs every field against the whole catalog: the call a strong model "
            "helps most."
        ),
        implemented_by="metasource.router.column_matcher.LLMColumnMatcher",
        calls=(
            "One per catalog slice per field group: the whole catalog at once unless it "
            "exceeds `router_match_max_chars`."
        ),
        checked=(
            "A ref that was not shown is discarded; a table named for a field is not an "
            "answer to it; a value read in a column's description must be in the words "
            "of the column's card, or the pick is graded low; type and unit fit are "
            "graded afterwards and cap the routing."
        ),
        prompt_at="metasource.router.column_matcher.PROMPT",
    ),
    Role(
        key="passage_reader",
        title="Passage reader",
        command="route",
        decides=(
            "Whether a passage states a field's value, what the value is, and which "
            "sentences say so."
        ),
        wants=(
            "It reads long passages for many fields and must quote them exactly: a "
            "strong model with a long context."
        ),
        implemented_by="metasource.router.passage_reader.LLMPassageReader",
        calls=(
            "One per passage per field group — each passage read once for many fields. "
            "A licence file is read only for the fields about the licence."
        ),
        checked=(
            "Every quote must be found in the passage, or the answer is capped at low "
            "and marked ungrounded; a located quote becomes the routing's citation. "
            "Extraction records the located quotes as evidence and grades the value "
            "interpreted, the lowest support, when it is not in them as written."
        ),
        prompt_at="metasource.router.passage_reader.PROMPT",
    ),
    Role(
        key="arbiter",
        title="Arbiter",
        command="extract",
        decides=(
            "Which of a field's disagreeing values answers it, whether they are the same "
            "value written differently, or whether the field holds several."
        ),
        wants=(
            "It weighs short values against their sentences or columns: a mid-sized "
            "model does."
        ),
        implemented_by="metasource.extract.arbiter.LLMArbiter",
        calls=(
            "One for every field still in conflict once code has settled what it can, "
            "split when they exceed `extract_arbiter_call_max_chars`. None when nothing "
            "is in conflict."
        ),
        checked=(
            "A decision must be choose, same, several or undecided, and a chosen value "
            "one the field was shown; a low-confidence choice is not acted on, and a "
            "field without a usable answer stays in conflict, saying why."
        ),
        prompt_at="metasource.extract.arbiter.PROMPT",
    ),
    Role(
        key="term_chooser",
        title="Term chooser",
        command="external-lookup",
        decides=(
            "Which of the ontology terms a search found for a value names what it means, "
            "or that none does."
        ),
        wants=(
            "It weighs short values against a few terms' labels and definitions: a "
            "mid-sized model does."
        ),
        implemented_by="metasource.external_lookup.terms.LLMTermChooser",
        calls=(
            "One for every value of the run that no term's label or synonym matches as "
            "written. None when every value matches one exactly."
        ),
        checked=(
            "A choice must be a candidate the value was shown, and one made with low "
            "confidence is not acted on; a chosen term is graded medium, and every "
            "candidate is kept beside it."
        ),
        prompt_at="metasource.external_lookup.terms.PROMPT",
    ),
)


def roles(command: str | None = None) -> Tuple[Role, ...]:
    """Every role, or the ones one command's ``--llm`` switch runs."""
    return tuple(r for r in ROLES if command is None or r.command == command)


def named(command: str) -> str:
    """The roles ``command`` runs, in words, as ``resolve`` gives
    ``prose reader and claim comparer``."""
    titles = [r.title.lower() for r in roles(command)]
    return titles[0] if len(titles) == 1 else f"{', '.join(titles[:-1])} and {titles[-1]}"


def role(key: str) -> Role:
    """One role by key.

    :raises ValueError: When no role has that key, naming the ones that do.
    """
    for r in ROLES:
        if r.key == key:
            return r
    raise ValueError(f"No LLM role {key!r}; the roles are {', '.join(r.key for r in ROLES)}.")
