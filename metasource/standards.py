"""
Metadata standards: the schemas whose fields the pipeline fills.

A standard is a YAML file of fields, each with a type, whether it is required, and a
description — what the router matches against the data, and what a model is shown::

    name: my_standard            # optional; defaults to the file name
    groups:                      # optional: the properties fields are grouped into
      description: What the dataset is about, its title and summary
      condition:                 # a property with properties of its own
        description: The conditions the animals were kept and tested in
        groups:
          test: The conditions during the measurement
    fields:
      title:
        type: str                # str, int, float, bool, list[str] or dict[str, float]
        required: true           # optional; defaults to false
        description: Title of the dataset
        note: >-                 # optional: your guidance to the models, shown to you too
          The dataset's own title, not the article's when they differ.
        group: description       # optional: one of `groups`, by its path: condition/test
      trait:
        type: str
        description: The trait measured
        values:                  # optional, for text: the only values the field takes
          development: time or rate of development, e.g. egg-to-adult time
          fecundity: reproductive output, e.g. eggs laid per female
      species:
        type: list[str]
        description: The species recorded
        link_to: [catalogue_of_life, ncbi_taxonomy]   # optional: each value linked to its entry
      genera:
        type: list[str]
        description: The genus of every species recorded
        fill_from: {field: species, take: genus}      # optional: a part of species' entry
      habitat:
        type: str
        description: The habitat sampled
        link_to: {vocabulary: ENVO, under: ENVO:00000428}   # a term of a declared vocabulary

A field's ``note`` is the standard's authors' guidance to the models that read the data
and the documents: what the field means, what values to look for, how they are written,
what to leave out. Every model role is shown it and told to follow it, so knowledge a
prompt lacks reaches the models without the prompt changing; the Standard viewer and
``metasource standard`` show it beside the description. The description stays what a
field is matched on without a model, so it can stay short.

A field's ``applies_when`` says when it applies — each field that decides it, and the
value, or one of the values, it must hold — and a group's covers every field in it::

    groups:
      chamber:
        description: The respirometry chamber
        applies_when: {trait: metabolic_rate}
    fields:
      salinity:
        type: float
        description: Salinity of the water
        applies_when: {aquatic: true}

Only a field whose values are listed, or a yes-or-no field, decides, so a value either is
the rule's or is not; a field cannot decide, through others, whether it applies itself.
Extraction applies the rules once every field is read
(:mod:`metasource.extract.applicability`): an empty field whose rule fails is
``not_applicable``, and no gap.

A group can **repeat** — a study's several conditions — its fields then filled per
record, so the values that belong together stay together
(:mod:`metasource.extract.repeating`)::

    groups:
      condition:
        description: The conditions the animals were kept and tested in
        repeats: true
        identified_by: [condition_label, temperature, photoperiod]
        records_from_data: {condition_label: test}

``identified_by`` names the fields that tell one record from another: a record found in
the data is a combination of their columns. ``records_from_data`` gives what such a
record takes until a source says otherwise. A field of a record is not looked up, and
decides no rule; a repeating group holds no other.

A field's ``generated_note`` is text a tool or an assistant wrote about the field — a
suggestion, kept apart from what the standard's authors wrote. It is shown beside the
note in the Standard viewer and ``metasource standard``, and never to the models: moved
into ``note``, it is guidance the authors stand behind. A property can carry one too.

A field's ``values`` are a controlled vocabulary: the only values it takes, each term
with its definition, or a plain list of terms. The models are shown them and asked for
one, so a value is often the term a sentence *means* rather than one it states; a value
written differently from a term (case, spacing) is written as the term, and one outside
the list is invalid. Only a text field, or a list of text, takes values.

A group organises fields, and changes nothing about how they are answered: a property
such as taxonomy spans several fields, a property can hold properties of its own, and
one with no field yet is still declared, so the views show what the standard has no
field for (:attr:`Standard.groups`). A standard needs no groups at all.

Two things can be looked up for a field, after extraction
(:mod:`metasource.external_lookup`), and either way it is read from the files like any
other field first:

- ``link_to`` — **entity linking**: the field's own value, as the files state it, is
  linked to the entry it names, and keeps its value. ``link_to: true`` uses the
  registries named on its nearest group, else on the standard; a registry or a list of
  tiers names them (:mod:`metasource.registries`); ``{vocabulary, under}`` names a
  vocabulary the standard declares, and the term its values fall under.
- ``fill_from`` — **missing information**: a part of the entry another field's value was
  linked to — a genus from a species' — fills this field where the files are silent, and
  checks it where they are not. A field another fills from is linked itself, where its
  group or the standard says, without a ``link_to`` of its own.

A group's or the standard's ``registry`` and ``vocabularies`` say what is *available*; a
field uses one only through its own ``link_to``. A standard written with the earlier
``lookup`` reads as the key it stands for
(:func:`~metasource.old_saved_files.upgrade_standard_field`).

The library holds no standard of its own, so it is tied to no domain. Standards live in
:data:`STANDARDS_DIR` (``data/standards/``), where one is passed by its file name —
``--standard quickstart`` reads ``data/standards/quickstart.yaml`` — and a file
anywhere else is passed by its path. ``quickstart``, written for the sample deposit, is
the one the repository ships, and the default.

:func:`read_standard` reads one, checked, as a :class:`Standard`: its fields, each a
:class:`FieldSpec`, and what it declares beside them. A file is read again only once it
has changed.
"""

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, get_origin

import yaml

from metasource.old_saved_files import upgrade_standard_field
from metasource.registries import REGISTRIES, Lookup, tiers_of
from metasource.vocabularies.base import VocabularyLink

#: Where standards live; a standard here is passed by its file name alone.
STANDARDS_DIR = Path(__file__).resolve().parents[1] / "data" / "standards"

_SUFFIXES = (".yaml", ".yml")

#: The type names a standard file may use, and the Python types they stand for.
FILE_TYPES: Dict[str, Any] = {
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "list[str]": List[str],
    "dict[str, float]": Dict[str, float],
}

Tiers = Tuple[Tuple[str, ...], ...]

#: When a field applies: each condition a field that decides it, and the values that
#: field must hold, one of them, for it to apply — every condition holding.
Rule = Tuple[Tuple[str, Tuple[Any, ...]], ...]


@dataclass(frozen=True)
class FieldSpec:
    """One field of a standard: what the router routes, extraction fills and the views
    show.

    ``description`` doubles as the retrieval query, so a standard with thin
    descriptions is a routing risk (an empty string here means the field carries no
    query signal of its own).
    """

    path: str            # the field's name in the standard, e.g. "spatial_coverage"
    description: str      # the field's description — the router's query
    type: str             # its type's name, as the models are shown it: "str", "Optional[list]"
    required: bool        # False for a field the standard does not require
    #: The type itself, which ``type`` only names: ``Optional[int]``. Extraction converts
    #: a raw value with it, so a value that cannot be the field's type is caught rather
    #: than written into the record. ``None`` on a spec built by hand rather than read
    #: from a standard — a tool's argument line, which no value is converted for.
    annotation: Any = None
    #: The registry lookup the standard declares on this field, if any: asked after
    #: extraction (:mod:`metasource.external_lookup`), and nothing to routing.
    lookup: Optional[Lookup] = None
    #: The property the standard groups the field under, if any — taxonomy, say. It
    #: organises the field, and changes nothing about how it is answered.
    group: Optional[str] = None
    #: What the standard adds to the description for the models: what values to look
    #: for, how they are written. Shown to every model role, never ranked on.
    note: Optional[str] = None
    #: The field's controlled vocabulary, when it has one: each term the field takes,
    #: with its definition or ``None``, in the standard's order.
    values: Optional[Tuple[Tuple[str, Optional[str]], ...]] = None
    #: The ontology the standard links the field's values to, if any: searched after
    #: extraction (:mod:`metasource.external_lookup`), and nothing to routing.
    vocabulary: Optional[VocabularyLink] = None
    #: When the field applies, as the standard says (``applies_when``, its groups' and its
    #: own): each field that decides it, and the values that field must hold, one of
    #: them — every condition holding. Empty for a field that always applies.
    applies_when: Rule = ()
    #: The repeating property the field is in, if any (``repeats``): its value is
    #: filled per record of it (:mod:`metasource.extract.repeating`), not once.
    record_group: Optional[str] = None
    #: What a tool or an assistant wrote about the field, for its authors to review;
    #: never shown to the models.
    generated_note: Optional[str] = None
    #: Where the registries it is looked up in are declared: "field", "group <path>" or
    #: "standard"; ``None`` for a field not looked up.
    lookup_scope: Optional[str] = None
    #: Where the vocabulary it links to is declared, as ``lookup_scope`` says it; ``None``
    #: for a field linked to none.
    vocabulary_scope: Optional[str] = None

    @property
    def terms(self) -> List[str]:
        """The terms of the field's vocabulary; empty for a field without one."""
        return [term for term, _ in self.values or ()]


@dataclass(frozen=True)
class Standard:
    """A standard as read, checked: its fields, in the file's order, and what it declares
    beside them. Shared by every caller reading the same file, so not to be changed."""

    name: str                       # the ``name`` in its file, or the file's name
    fields: Tuple[FieldSpec, ...]
    #: The properties it groups its fields into, each by its path — ``condition``,
    #: ``condition/test`` — with its definition, a property before its own, in the
    #: file's order; empty for a standard that declares none.
    groups: Dict[str, str] = field(default_factory=dict)
    #: The registries it declares beyond its fields' lookups, as tiers: for itself,
    #: under ``""``, and for each property that names some, by its path. A field looked
    #: up names its own, or takes its property's — the nearest first — else the
    #: standard's.
    registries: Dict[str, Tiers] = field(default_factory=dict)
    #: The vocabularies it declares — ontologies its values could be linked to — for
    #: itself (under ``""``) and each property (by its path), each by name with its
    #: ``url`` and its ``note``. A field uses one only by linking to it.
    vocabularies: Dict[str, Dict[str, Dict[str, str]]] = field(default_factory=dict)
    #: Each property that repeats — a study's several test conditions — by its path,
    #: with the fields that tell its records apart.
    repeating: Dict[str, "RepeatingGroup"] = field(default_factory=dict)

    @property
    def schema_name(self) -> str:
        """What a routing plan records it as, so a plan is extracted against the
        standard it was routed for: ``QuickstartMetadata`` for ``quickstart``."""
        return "".join(part.capitalize() for part in self.name.split("_")) + "Metadata"


#: Each standard read, by its file: the file's state when read, and what it read as.
_cache: Dict[Path, Tuple[Tuple[int, int], Standard]] = {}


def read_standard(standard: str | Path) -> Standard:
    """A standard, by name or path, read and checked; read again only once its file has
    changed. A mistake in the file is a ``ValueError`` naming the file and the field it
    is in."""
    path = standard_path(standard)
    if not path.is_file():
        raise ValueError(f"No standard file at {path}.")
    stat = path.stat()
    state = (stat.st_mtime_ns, stat.st_size)
    key = path.resolve()
    if key in _cache and _cache[key][0] == state:
        return _cache[key][1]
    read = _read_standard(path)
    _cache[key] = (state, read)
    return read


def standard_names() -> List[str]:
    """The standards in :data:`STANDARDS_DIR`, by the names they are passed as."""
    return sorted(path.stem for path in STANDARDS_DIR.glob("*") if path.suffix in _SUFFIXES)


def is_standard_file(standard: str) -> bool:
    """Whether ``standard`` is a path to a file rather than a name in :data:`STANDARDS_DIR`."""
    return Path(standard).suffix.lower() in _SUFFIXES


def standard_path(standard: str | Path) -> Path:
    """The file a standard is read from: the path given, or the named one in the folder."""
    if is_standard_file(str(standard)):
        return Path(standard)
    for suffix in _SUFFIXES:
        path = STANDARDS_DIR / f"{standard}{suffix}"
        if path.is_file():
            return path
    raise ValueError(
        f"Unknown standard {standard!r}: pass the path to a .yaml standard file, or one of "
        f"{', '.join(standard_names()) or 'none'} in {STANDARDS_DIR}."
    )


#: What joins the names of a property and its own in a group's path.
GROUP_SEPARATOR = "/"


def group_parents(group: str) -> List[str]:
    """A group's path and every property above it, outermost first:
    ``["condition", "condition/test"]`` for ``condition/test``."""
    names = group.split(GROUP_SEPARATOR)
    return [GROUP_SEPARATOR.join(names[:depth]) for depth in range(1, len(names) + 1)]


def group_label(group: Optional[str]) -> str:
    """A group's path as a reader reads it: ``condition › test``; empty for no group."""
    return " › ".join((group or "").split(GROUP_SEPARATOR)) if group else ""


def _groups(
    path: Path, declared: Any, parent: str = "", registries: Optional[Dict[str, Tiers]] = None,
    vocabularies: Optional[Dict[str, Dict[str, Dict[str, str]]]] = None,
    rules: Optional[Dict[str, Any]] = None,
    repeating: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, str]:
    """``groups`` as a property's path to its definition, checked. A property is its
    definition, or a mapping of its ``description``, the ``registry`` its fields are
    looked up in, the ``vocabularies`` proposed for it, when its fields apply
    (``applies_when``), whether it repeats (``repeats``, ``identified_by``,
    ``records_from_data``), and its own ``groups``; ``registries``, ``vocabularies``,
    ``rules`` and ``repeating`` collect what it declares."""
    if not isinstance(declared, dict):
        raise ValueError(f"{path}: `groups` maps each property to its definition.")
    found: Dict[str, str] = {}
    for name, value in declared.items():
        name = str(name)
        where = f"{parent}{GROUP_SEPARATOR}{name}" if parent else name
        if GROUP_SEPARATOR in name or not name.strip():
            raise ValueError(f"{path}: group {where!r} needs a name without "
                             f"{GROUP_SEPARATOR!r}.")
        own: Any = {}
        if isinstance(value, dict):
            if set(value) - {"description", "generated_note", "registry", "vocabularies",
                             "applies_when", "repeats", "identified_by",
                             "records_from_data", "groups"}:
                raise ValueError(f"{path}: group {where!r} takes a description, a generated "
                                 "note, a registry, vocabularies, when its fields apply "
                                 "(applies_when), whether it repeats (repeats, "
                                 "identified_by, records_from_data) and its own groups, "
                                 "nothing else.")
            repeat = {key: value[key] for key in ("repeats", "identified_by",
                                                  "records_from_data") if key in value}
            if repeat and repeating is not None:
                repeating[where] = repeat
            if value.get("applies_when") is not None and rules is not None:
                rules[where] = value["applies_when"]
            _generated_note(path, f"group {where!r}", value.get("generated_note"))
            if value.get("registry") is not None and registries is not None:
                registries[where] = _tiers(path, f"group {where!r}", value["registry"])
            if value.get("vocabularies") is not None and vocabularies is not None:
                vocabularies[where] = _vocabularies(path, f"group {where!r}",
                                                    value["vocabularies"])
            value, own = value.get("description"), value.get("groups") or {}
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{path}: group {where!r} needs a definition, a line of text.")
        found[where] = value.strip()
        found.update(_groups(path, own, where, registries, vocabularies, rules, repeating))
    return found


def _vocabularies(path: Path, where: str, declared: Any) -> Dict[str, Dict[str, str]]:
    """``vocabularies`` as written, checked: each by its name, to its ``url``, or to a
    mapping of its ``url``, a ``note``, and its id in OLS, ``ols`` — its name in lower
    case unless given."""
    if not isinstance(declared, dict) or not declared:
        raise ValueError(f"{path}: {where} has vocabularies; map each name to its url, or "
                         "to its url and a note.")
    found: Dict[str, Dict[str, str]] = {}
    for name, value in declared.items():
        entry = {"url": value} if isinstance(value, str) else value
        if not isinstance(entry, dict) or not isinstance(entry.get("url"), str) or (
                set(entry) - {"url", "note", "ols"}) or not isinstance(entry.get("note", ""), str):
            raise ValueError(f"{path}: {where}'s vocabulary {name!r} needs a url, and may "
                             "have a note and its id in OLS.")
        found[str(name)] = {"url": entry["url"].strip(),
                            "note": " ".join(str(entry.get("note") or "").split()),
                            **({"ols": str(entry["ols"]).strip()} if entry.get("ols") else {})}
    return found


def _tiers(path: Path, where: str, named: Any) -> Tiers:
    """A ``registry`` as written, checked: tiers of known registries, each once."""
    shaped = isinstance(named, str) or (
        isinstance(named, list) and named and all(
            isinstance(tier, str) or (isinstance(tier, list) and tier
                                      and all(isinstance(n, str) for n in tier))
            for tier in named))
    tiers = tiers_of(named) if shaped else ()
    names = [name for tier in tiers for name in tier]
    if not tiers or len(set(names)) != len(names):
        raise ValueError(
            f"{path}: {where} names its registries as one, or a list of tiers asked in "
            "order — a tier one registry, or a list of those sharing its order — each once."
        )
    for name in names:
        if name not in REGISTRIES:
            raise ValueError(f"{path}: {where} names {name!r}; use one of "
                             f"{', '.join(REGISTRIES)}.")
    return tiers


def _type_name(annotation: Any) -> str:
    """A type's name as the models are shown it: ``str``; ``list`` for ``List[str]``."""
    origin = get_origin(annotation)
    return getattr(origin or annotation, "__name__", str(annotation))


def _read_standard(path: Path) -> Standard:
    """The standard in the file at ``path``, checked."""
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as error:
        raise ValueError(f"{path}: not valid YAML: {' '.join(str(error).split())}") from error
    written_fields = data.get("fields") if isinstance(data, dict) else None
    if not isinstance(written_fields, dict) or not written_fields:
        raise ValueError(f"{path}: a standard file needs a non-empty `fields` mapping.")
    declared: Dict[str, Tiers] = {}
    vocabularies: Dict[str, Dict[str, Dict[str, str]]] = {}
    if data.get("registry") is not None:
        declared[""] = _tiers(path, "the standard", data["registry"])
    if data.get("vocabularies") is not None:
        vocabularies[""] = _vocabularies(path, "the standard", data["vocabularies"])
    group_rules: Dict[str, Any] = {}
    repeat_declared: Dict[str, Dict[str, Any]] = {}
    groups = _groups(path, data.get("groups") or {}, registries=declared,
                     vocabularies=vocabularies, rules=group_rules, repeating=repeat_declared)
    known = {key.replace(" ", ""): value for key, value in FILE_TYPES.items()}
    fields: Dict[str, FieldSpec] = {}
    for name, written in written_fields.items():
        name = str(name)
        written = upgrade_standard_field(path, name, written or {})
        type_name = str(written.get("type", "str")).replace(" ", "").lower()
        if type_name not in known:
            raise ValueError(
                f"{path}: field {name!r} has type {written.get('type')!r}; "
                f"use one of {', '.join(FILE_TYPES)}."
            )
        if not written.get("description"):
            raise ValueError(f"{path}: field {name!r} needs a description.")
        note = written.get("note")
        if note is not None and (not isinstance(note, str) or not note.strip()):
            raise ValueError(f"{path}: field {name!r} has a note; make it a line of text.")
        generated = _generated_note(path, f"field {name!r}", written.get("generated_note"))
        values = _vocabulary(path, name, written.get("values"), type_name)
        own = (_vocabularies(path, f"field {name!r}", written["vocabularies"])
               if written.get("vocabularies") is not None else {})
        link_to, fill_from = _keys_of(path, name, written)
        required = bool(written.get("required", False))
        group = written.get("group")
        if group is not None and str(group) not in groups:
            raise ValueError(
                f"{path}: field {name!r} is in group {group!r}, which `groups` does not "
                f"declare; declare it there, with its definition (a property's own by its "
                f"path: condition{GROUP_SEPARATOR}test)."
            )
        group = str(group) if group is not None else None
        lookup, scope, vocabulary = _link(
            path, name, link_to, _inherited(group, declared),
            lambda named: _vocabulary_named(named, own, group, vocabularies),
        ) if link_to is not None else (_fill(path, name, fill_from), None, None)
        annotation = known[type_name]
        fields[name] = FieldSpec(
            path=name,
            description=str(written["description"]),
            type=_type_name(annotation) if required else f"Optional[{_type_name(annotation)}]",
            required=required,
            annotation=annotation if required else Optional[annotation],
            lookup=lookup,
            group=group,
            note=" ".join(note.split()) if note else None,
            values=tuple(values.items()) if values else None,
            vocabulary=VocabularyLink(vocabulary["name"], vocabulary["ols"],
                                      vocabulary["under"]) if vocabulary else None,
            generated_note=generated,
            lookup_scope=scope,
            vocabulary_scope=vocabulary["scope"] if vocabulary else None,
        )
    for name in fields:
        lookup = fields[name].lookup
        if lookup is None or lookup.links:
            continue
        source = fields.get(lookup.source) if lookup.source != name else None
        if source is None or (source.lookup is not None and not source.lookup.links):
            raise ValueError(
                f"{path}: field {name!r} takes the {lookup.take} of {lookup.source!r}, "
                "which is not another field of this standard whose own value is linked."
            )
        if source.lookup is None:
            # A field another takes from is linked itself, where its group says.
            inherited = _inherited(source.group, declared)
            if inherited is None:
                raise ValueError(
                    f"{path}: field {name!r} takes the {lookup.take} of {lookup.source!r}, "
                    f"which names no registry, nor do its group or the standard: give "
                    f"{lookup.source!r} `link_to: {{registry: …}}`."
                )
            source = fields[lookup.source] = replace(
                source, lookup=Lookup(inherited[0]), lookup_scope=inherited[1])
        _check_part(path, name, lookup.take, source.lookup.tiers)
        fields[name] = replace(fields[name],
                               lookup=Lookup(source.lookup.tiers, lookup.source, lookup.take),
                               lookup_scope=source.lookup_scope)
    _apply_rules(path, fields, group_rules, {str(name): (written or {}).get("applies_when")
                                             for name, written in written_fields.items()})
    repeating = _repeating(path, fields, repeat_declared, groups)
    return Standard(str(data.get("name") or path.stem), tuple(fields.values()), groups,
                    declared, vocabularies, repeating)


@dataclass(frozen=True)
class RepeatingGroup:
    """A property a dataset can hold several of — a study's conditions — its fields
    filled per record rather than once (:mod:`metasource.extract.repeating`)."""

    path: str
    #: The fields whose values tell one record from another: a record per combination.
    identified_by: Tuple[str, ...]
    #: The value each of these fields takes in a record found in the data, until a
    #: source states another: the conditions measurements were taken under are tests.
    records_from_data: Dict[str, Any] = field(default_factory=dict)
    #: The property's definition, as the standard gives it: what a model reading for its
    #: records is told a record is.
    description: str = ""

    @property
    def name(self) -> str:
        """Its own name, the last of its path: what a record's metadata calls it."""
        return self.path.split(GROUP_SEPARATOR)[-1]

    def described(self) -> str:
        """It in words: ``condition repeats: a record per condition_label × temperature;
        a record found in the data takes condition_label test until a source says``."""
        taken = "; ".join(f"{name} {value}" for name, value in self.records_from_data.items())
        return (f"{group_label(self.path)} repeats: a record per "
                f"{' × '.join(self.identified_by)}"
                + (f"; a record found in the data takes {taken}, until a source says "
                   "otherwise" if taken else ""))


def _repeating(path: Path, fields: Dict[str, FieldSpec],
               declared: Dict[str, Dict[str, Any]],
               groups: Dict[str, str]) -> Dict[str, RepeatingGroup]:
    """The repeating properties, checked, and each field's ``record_group``: the one it is
    in. A field of a record is filled per record, so it is neither looked up nor decides
    whether another applies (not yet); a repeating property holds none of its own, and
    its name is not a field's."""
    found: Dict[str, RepeatingGroup] = {}
    for where, raw in declared.items():
        if raw.get("repeats") is not True:
            raise ValueError(f"{path}: group {where!r} says which fields identify its records, "
                             "or what a record found in the data takes, but not that it "
                             "repeats: add `repeats: true`.")
        inside = [name for name, spec in fields.items() if spec.group
                  and (spec.group == where
                       or spec.group.startswith(f"{where}{GROUP_SEPARATOR}"))]
        identified = raw.get("identified_by")
        if (not isinstance(identified, list) or not identified
                or any(str(name) not in inside for name in identified)):
            raise ValueError(f"{path}: group {where!r} repeats; give `identified_by`, the "
                             f"fields of the group that tell its records apart: some of "
                             f"{', '.join(inside) or 'its fields, which it has none of'}.")
        taken = raw.get("records_from_data") or {}
        if not isinstance(taken, dict):
            raise ValueError(f"{path}: group {where!r}'s `records_from_data` maps a field of "
                             "the group to the value a record found in the data takes.")
        for name, value in taken.items():
            terms = fields[str(name)].terms if str(name) in fields else []
            if str(name) not in inside or (terms and value not in terms):
                raise ValueError(
                    f"{path}: group {where!r}'s records found in the data take {name!r} "
                    f"{value!r}; name a field of the group"
                    + (f", and one of {', '.join(terms)}" if terms else "") + ".")
        if where.split(GROUP_SEPARATOR)[-1] in fields:
            raise ValueError(f"{path}: group {where!r} repeats, and a record's metadata is "
                             f"named after it, as is the field {where.split(GROUP_SEPARATOR)[-1]!r}: "
                             "rename one.")
        found[where] = RepeatingGroup(where, tuple(map(str, identified)),
                                      {str(k): v for k, v in taken.items()}, groups[where])
    for outer in found:
        for inner in found:
            if inner.startswith(f"{outer}{GROUP_SEPARATOR}"):
                raise ValueError(f"{path}: group {inner!r} repeats inside {outer!r}, which "
                                 "repeats too; records within records are not read yet.")
    for name, spec in fields.items():
        group = spec.group
        record_group = next(
            (where for where in found if group and (
                group == where or group.startswith(f"{where}{GROUP_SEPARATOR}"))), None)
        if record_group and (spec.lookup or spec.vocabulary):
            raise ValueError(f"{path}: field {name!r} is in {record_group!r}, "
                             "which repeats: a field of a record is not looked up yet.")
        fields[name] = replace(spec, record_group=record_group)
    for name, spec in fields.items():
        for decider, _ in spec.applies_when:
            if fields[decider].record_group:
                raise ValueError(f"{path}: whether {name!r} applies is decided by "
                                 f"{decider!r}, a field of a record: only a field the "
                                 "dataset holds once can decide.")
    return found


def _apply_rules(path: Path, fields: Dict[str, FieldSpec], group_rules: Dict[str, Any],
                 field_rules: Dict[str, Any]) -> None:
    """Each field's ``applies_when``: its groups' rules, outermost first, then its own,
    every condition checked — a field of this standard that decides it, by one of that
    field's listed values, or true or false for a yes-or-no field — and no field
    deciding, through others, whether it applies itself."""
    groups = {where: _rule(path, f"group {where!r}", rule, fields)
              for where, rule in group_rules.items()}
    for name, spec in fields.items():
        rule: Rule = ()
        for parent in group_parents(spec.group) if spec.group else []:
            rule += groups.get(parent, ())
        if field_rules.get(name) is not None:
            rule += _rule(path, f"field {name!r}", field_rules[name], fields)
        fields[name] = replace(spec, applies_when=rule)
    for name in fields:
        _no_cycle(path, name, fields, [])


def _rule(path: Path, where: str, declared: Any, fields: Dict[str, FieldSpec]) -> Rule:
    """An ``applies_when`` as written, checked: each field that decides, to a value, or a
    list of values, one of which it must hold."""
    if not isinstance(declared, dict) or not declared:
        raise ValueError(f"{path}: {where} has `applies_when`; map each field that decides "
                         "whether it applies to the value, or the values, it must hold.")
    rule = []
    for decider, wanted in declared.items():
        decider = str(decider)
        if decider not in fields:
            raise ValueError(f"{path}: {where} applies when {decider!r} holds a value, but "
                             f"the standard has no field {decider!r}.")
        values = tuple(wanted) if isinstance(wanted, list) else (wanted,)
        terms = fields[decider].terms
        yes_or_no = fields[decider].annotation in (bool, Optional[bool])
        if not terms and not yes_or_no:
            raise ValueError(
                f"{path}: {where} applies when {decider!r} holds a value, but {decider!r} "
                "lists no values and is no yes-or-no field: only a field whose values are "
                "listed, or true or false, can decide whether another applies."
            )
        allowed = [True, False] if yes_or_no else terms
        wrong = [value for value in values
                 if not any(value is option or value == option for option in allowed)
                 or isinstance(value, bool) != yes_or_no]
        if not values or wrong:
            raise ValueError(f"{path}: {where} applies when {decider!r} is "
                             f"{', '.join(map(repr, wrong or ['nothing']))}; use "
                             f"{' or '.join(map(str, allowed))}.")
        rule.append((decider, values))
    return tuple(rule)


def rule_text(rule: Sequence[Tuple[str, Tuple[Any, ...]]]) -> str:
    """A rule in words: ``trait_type is metabolic_rate and breathing_mode is aquatic
    or aerial``."""
    def word(value: Any) -> str:
        return ("true" if value else "false") if isinstance(value, bool) else str(value)

    return " and ".join(f"{decider} is {' or '.join(map(word, wanted))}"
                        for decider, wanted in rule)


def _no_cycle(path: Path, name: str, fields: Dict[str, FieldSpec], seen: List[str]) -> None:
    """Refuse a field whose rule depends, through the fields deciding it, on itself."""
    if name in seen:
        raise ValueError(f"{path}: whether {name!r} applies depends on itself: "
                         f"{' → '.join([*seen[seen.index(name):], name])}.")
    for decider, _ in fields[name].applies_when:
        _no_cycle(path, decider, fields, [*seen, name])


def _generated_note(path: Path, where: str, declared: Any) -> Optional[str]:
    """A ``generated_note``, checked: a line of text, or none."""
    if declared is None:
        return None
    if not isinstance(declared, str) or not declared.strip():
        raise ValueError(f"{path}: {where} has a generated note; make it a line of text.")
    return " ".join(declared.split())


def _vocabulary_named(
    named: str, own: Dict[str, Dict[str, str]], group: Optional[str],
    declared: Dict[str, Dict[str, Dict[str, str]]],
) -> Optional[Dict[str, str]]:
    """The vocabulary ``named``, as declared nearest a field: its own, its group's and those
    of the groups it is in, the standard's, else any property's; with its ``scope``."""
    scopes = [(own, "field")]
    scopes += [(declared.get(parent, {}), f"group {group_label(parent)}")
               for parent in reversed(group_parents(group) if group else [])]
    scopes.append((declared.get("", {}), "standard"))
    scopes += [(entries, f"group {group_label(where)}")
               for where, entries in declared.items() if where]
    for vocabularies, scope in scopes:
        if named in vocabularies:
            return {**vocabularies[named], "name": named, "scope": scope}
    return None


def _vocabulary(
    path: Path, name: str, declared: Any, type_name: str,
) -> Optional[Dict[str, Optional[str]]]:
    """A field's ``values``, checked: terms, each with its definition or none, each once —
    for a text field, or a list of text."""
    if declared is None:
        return None
    if type_name not in ("str", "list[str]"):
        raise ValueError(f"{path}: field {name!r} has values, but only a text field, or a "
                         "list of text, takes values.")
    if isinstance(declared, list) and all(isinstance(term, str) for term in declared):
        terms: Dict[str, Optional[str]] = {term.strip(): None for term in declared}
    elif isinstance(declared, dict) and all(
            isinstance(definition, str) or definition is None
            for definition in declared.values()):
        terms = {str(term).strip(): " ".join(definition.split()) if definition else None
                 for term, definition in declared.items()}
    else:
        raise ValueError(f"{path}: field {name!r} has values; list its terms, or map each "
                         "term to its definition.")
    count = len(declared)
    if not terms or "" in terms or len(terms) != count or len(
            {" ".join(term.lower().replace("_", " ").split()) for term in terms}) != count:
        raise ValueError(f"{path}: field {name!r} has values; give each term once, "
                         "however it is written.")
    return terms


def _inherited(group: Optional[str], declared: Dict[str, Tiers]) -> Optional[Tuple[Tiers, str]]:
    """The registries a field in ``group`` is looked up in when its lookup names none:
    its property's — the nearest first — else the standard's; with where they are
    declared."""
    for parent in reversed(group_parents(group) if group else []):
        if parent in declared:
            return declared[parent], f"group {group_label(parent)}"
    if "" in declared:
        return declared[""], "standard"
    return None


#: How a field says what is looked up for it.
LINK_TO, FILL_FROM = "link_to", "fill_from"


def vocabulary_named(linked: VocabularyLink) -> str:
    """The vocabulary a field links to, with its branch: ``ENVO, under ENVO:00000428``."""
    return linked.name + (f", under {linked.under}" if linked.under else "")


def _keys_of(path: Path, name: str, field: Dict[str, Any]) -> Tuple[Any, Any]:
    """A field's ``link_to`` and ``fill_from``, at most one of them."""
    given = [key for key in (LINK_TO, FILL_FROM) if field.get(key) is not None]
    if len(given) > 1:
        raise ValueError(f"{path}: field {name!r} has {' and '.join(given)}; give it one: "
                         "`link_to` to link its own value, or `fill_from` to take a part of "
                         "another field's entry.")
    return field.get(LINK_TO), field.get(FILL_FROM)


def _link(
    path: Path, name: str, declared: Any, inherited: Optional[Tuple[Tiers, str]],
    find_vocabulary,
) -> Tuple[Optional[Lookup], Optional[str], Optional[Dict[str, str]]]:
    """A field's ``link_to``, checked: the registries its own value is linked in, and
    where they are declared — or the vocabulary it is linked to, and the branch.

    ``true`` takes the registries of its nearest group, else the standard's; a registry or
    a list of tiers names them; ``{vocabulary, under}`` names a vocabulary the standard
    declares, and the term whose branch a value must be in.
    """
    if declared is True:
        if inherited is None:
            raise ValueError(f"{path}: field {name!r} links to no registry: name one on "
                             "`link_to`, on its group or on the standard.")
        return Lookup(inherited[0]), inherited[1], None
    if isinstance(declared, dict) and declared.get("vocabulary") is not None:
        if set(declared) - {"vocabulary", "under"}:
            raise ValueError(f"{path}: field {name!r} links to a vocabulary; give it "
                             "`vocabulary`, and `under`, the term its values fall under.")
        return None, None, _linked_vocabulary(path, name, declared, find_vocabulary)
    named = declared.get("registry") if isinstance(declared, dict) else declared
    if isinstance(declared, dict) and set(declared) - {"registry"}:
        named = None
    if isinstance(named, str) and named not in REGISTRIES and find_vocabulary(named):
        return None, None, _linked_vocabulary(path, name, {"vocabulary": named},
                                              find_vocabulary)
    if named is None or named is False:
        raise ValueError(
            f"{path}: field {name!r} has `link_to`; write `link_to: true` for the registries "
            "its group names, a registry or a list of them, or `link_to: {vocabulary: …}`."
        )
    return Lookup(_tiers(path, f"field {name!r}", named)), "field", None


def _linked_vocabulary(path: Path, name: str, declared: Dict[str, Any],
                       find_vocabulary) -> Dict[str, str]:
    """The vocabulary a field links to, as the standard declares it, with ``under``."""
    named = str(declared["vocabulary"])
    entry = find_vocabulary(named)
    if entry is None:
        raise ValueError(
            f"{path}: field {name!r} links to {named!r}, which the standard declares under no "
            "`vocabularies`: declare it on the field, a property or the standard."
        )
    under = declared.get("under")
    if under is not None and (not isinstance(under, str) or not under.strip()):
        raise ValueError(f"{path}: field {name!r} links to {named!r} under a term; give the "
                         "term's id, such as ENVO:00000428.")
    return {**entry, "ols": entry.get("ols") or named.lower(),
            "under": str(under).strip() if under else ""}


def _fill(path: Path, name: str, declared: Any) -> Optional[Lookup]:
    """A field's ``fill_from``, checked: the field whose entry it takes a part of, and
    the part. Its registries are that field's, filled in once every field is read."""
    if declared is None or declared is False:
        return None
    if isinstance(declared, dict) and {"field", "take"} <= set(declared):
        if set(declared) - {"field", "take"}:
            raise ValueError(
                f"{path}: field {name!r} takes the {declared['take']} of "
                f"{declared['field']!r}, so it is asked in that field's registries; name "
                "them there, not here."
            )
        return Lookup((), str(declared["field"]), str(declared["take"]))
    raise ValueError(f"{path}: field {name!r} has `fill_from`; give it `field`, the field "
                     "whose entry it takes a part of, and `take`, the part.")


def _check_part(path: Path, name: str, take: str, tiers: Tiers) -> None:
    """Refuse a part one of the registries does not give."""
    for registry in (n for tier in tiers for n in tier):
        client = REGISTRIES[registry]
        if take not in client.parts:
            raise ValueError(
                f"{path}: field {name!r} takes {take!r} from {client.title}; "
                f"use one of {', '.join(client.parts)}."
            )


def base_type_name(annotation: Any) -> str:
    """A field's type without its ``Optional[...]``, for a view that says whether a field
    is required on its own: ``int`` for ``Optional[int]``, ``List[str]``."""
    name = (annotation.__name__ if isinstance(annotation, type)
            else str(annotation).replace("typing.", ""))
    if name.startswith("Optional[") and name.endswith("]"):
        return name[len("Optional["):-1]
    return name
