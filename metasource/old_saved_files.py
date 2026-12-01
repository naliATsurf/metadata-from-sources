"""Files saved by older versions, read as the current version writes them.

A saved file outlives the version that wrote it: a schema, a catalog, a routing plan, a
record, the external lookups. Rather than every reader knowing every shape its file ever
had, each passes what it read through the function here for its kind of data, and itself
knows only the current shape. Each function takes what was read from the file and
returns it as the current version would have written it. Data already in the current
shape comes back unchanged, so passing it twice changes nothing.

A key a later version added, which an older file lacks, needs nothing here: its reader
gives it its empty default. What is here is every old shape that needs more than that:

========================================  ==============================================
:func:`upgrade_schema_field`              ``lookup:``, the key ``link_to`` and
                                          ``fill_from`` were once one
:func:`upgrade_plan`                      a plan that did not say if a passage reader
                                          read its documents
:func:`upgrade_routing`                   a grade named ``assurance``; candidates not yet
                                          graded one by one; a field routed to a registry;
                                          one judge's choice and note for the field
:func:`upgrade_column`                    an unconfirmed quote kept among the conflicts;
                                          claims that did not say if they agree
:func:`upgrade_field_value`               a varying field without its values; values
                                          considered without their role; the lookup
                                          outcome ``same``; a linked entry kept as its link
:func:`upgrade_looked_up_field`           the outcome ``same``, now ``confirmed``
:func:`upgrade_linked_entry`              an entry kept as its link alone
:func:`upgrade_record`                    a ``routing`` kept in the record; its values;
                                          the schema under the key ``standard``
:func:`upgrade_lookups`                   its fields; the schema under ``standard``
:func:`upgrade_batch`                     the schema under ``standard``
:func:`with_schema_key`                   a schema named ``standard``, and one in
                                          ``data/standards``, now ``data/schemas``
========================================  ==============================================

The classes these serve call them, so nothing here imports them when it is imported.
"""

from __future__ import annotations

from typing import Any, Dict, List

#: The kind of candidate a plan saved by an older version routed a looked-up field to: a
#: registry, asked in extraction then.
_REGISTRY_LOOKUP = "registry_lookup"

#: How a catalog saved before a column kept its unconfirmed quote apart wrote the note,
#: among the column's conflicts.
_UNCONFIRMED_NOTE = "reader evidence unconfirmed"

#: Lookup outcomes under the names an older version gave them.
_RENAMED_OUTCOMES = {"same": "confirmed", "filled": "added"}

#: What a schema was called, and the folder the shipped ones were in, before both were
#: renamed: a file names the schema it was made for under the key ``standard``, and by
#: a path in ``data/standards``.
_OLD_SCHEMA_KEY, _OLD_SCHEMAS_FOLDER, _SCHEMAS_FOLDER = (
    "standard", "data/standards/", "data/schemas/")


def with_schema_key(data: Dict[str, Any]) -> Dict[str, Any]:
    """``data`` naming its schema under ``schema``, as a file saved before schemas were
    called that named it under ``standard``; a schema in ``data/standards`` named in
    ``data/schemas``, where it moved."""
    if _OLD_SCHEMA_KEY not in data or "schema" in data:
        return data
    data = {("schema" if key == _OLD_SCHEMA_KEY else key): value for key, value in data.items()}
    if isinstance(data["schema"], str):
        data["schema"] = data["schema"].replace(_OLD_SCHEMAS_FOLDER, _SCHEMAS_FOLDER)
    return data


# ---------------------------------------------------------------------------
# A schema
# ---------------------------------------------------------------------------


def upgrade_schema_field(path: Any, name: str, field: Dict[str, Any]) -> Dict[str, Any]:
    """A field of a schema file written with ``lookup``, as the key it stands for:
    ``lookup: {from, take}`` as ``fill_from: {field, take}``, any other as ``link_to``.
    ``path`` and ``name`` say where a field giving both is, which is refused."""
    if field.get("lookup") is None:
        return field
    given = [key for key in ("link_to", "fill_from", "lookup") if field.get(key) is not None]
    if len(given) > 1:
        raise ValueError(f"{path}: field {name!r} has {' and '.join(given)}; give it one: "
                         "`link_to` to link its own value, or `fill_from` to take a part of "
                         "another field's entry.")
    lookup = field["lookup"]
    rest = {key: value for key, value in field.items() if key != "lookup"}
    if lookup is False:
        return rest
    if isinstance(lookup, dict) and {"from", "take"} <= set(lookup):
        return {**rest, "fill_from": {
            "field": lookup["from"], "take": lookup["take"],
            **{key: value for key, value in lookup.items() if key not in ("from", "take")}}}
    return {**rest, "link_to": lookup}


# ---------------------------------------------------------------------------
# A routing plan
# ---------------------------------------------------------------------------


def upgrade_plan(data: Dict[str, Any]) -> Dict[str, Any]:
    """A routing plan.

    A plan saved before it said whether a passage reader read its documents
    (``passages_read``) was read by one if any field kept a passage's value, or a judge
    chose a passage for a field the documents lead: a plan saved before the reader read
    values. Its routings are upgraded one by one (:func:`upgrade_routing`).
    """
    if "passages_read" in data:
        return data
    routings = [routing for routing in (data.get("routings") or {}).values()
                if isinstance(routing, dict)]
    return {**data, "passages_read": any(
        routing.get("judge_values") or routing.get("passage_values")
        or (routing.get("judge_choice") and _led_by(routing) == "quoted_span")
        for routing in routings)}


def upgrade_routing(data: Dict[str, Any]) -> Dict[str, Any]:
    """One field's routing.

    - Its grade was named ``assurance`` before ``match``.
    - A plan saved before each candidate was graded grades the field alone (and keeps a
      ``bucket``, its leading source's type, which the candidates say): each candidate
      takes the grade the plan did record (:func:`_graded`).
    - A field the schema looks up was once routed to its registries alone, so its files
      were not searched for it: it is unanswered, to be routed again.
    - The values the passage reader read were ``judge_values`` before
      ``passage_values``. One judge's choice and note stood for the field
      (``judge_choice``, ``judge_note``, ``judge_grounded``), each judge's now its own
      (:func:`_judge_note`).
    """
    data = dict(data)
    if "match" not in data and "assurance" in data:
        data["match"] = data.pop("assurance")
    if "judge_values" in data:
        data.setdefault("passage_values", data.pop("judge_values"))
    _judge_note(data)
    candidates = list(data.get("candidates") or [])
    if any(candidate.get("kind") == _REGISTRY_LOOKUP for candidate in candidates):
        return {
            "field_path": data["field_path"], "query": data.get("query", ""),
            "match": "none", "status": "unanswered",
            "unanswered_note": "routed to a registry by an older version, so its files "
                               "were not searched for it: route again",
        }
    data["candidates"] = _graded(candidates, list(data.get("passage_values") or []),
                                 data.get("match", "none"))
    return data


def _judge_note(data: Dict[str, Any]) -> None:
    """The one judge's choice and note an older plan kept for a field, as the judge's
    own, in place. They were the column matcher's when a column led, and the router's
    when nothing answered the field. For a tool or a passage they repeated what is kept
    already, the tool's note and each passage's reason, and are dropped."""
    choice, note = data.pop("judge_choice", None), data.pop("judge_note", None)
    data.pop("judge_grounded", None)
    if data.get("status") == "unanswered":
        if note:
            data.setdefault("unanswered_note", note)
    elif _led_by(data) in ("computed_column", "column_description"):
        data.setdefault("column_choice", choice)
        data.setdefault("column_note", note)


def _led_by(routing: Dict[str, Any]) -> Any:
    """The kind of a saved routing's leading candidate; ``None`` with no candidate."""
    candidates = routing.get("candidates") or []
    return candidates[0].get("kind") if candidates and isinstance(candidates[0], dict) else None


def _graded(candidates: List[Dict[str, Any]], values: List[Dict[str, Any]],
            match: str) -> List[Dict[str, Any]]:
    """Candidates saved before each was graded, given the grades the plan did record: a
    sentence its passage reader's confidence, saved with the value its passage gives,
    and every other candidate the field's grade, the one grade the plan made.

    A sentence is matched to its passage's value by its citation; a passage none of
    whose quotes was located was kept whole, and the values citing nothing take the
    uncited passages in order, as the router appended them.
    """
    cited = {citation: stated.get("confidence", "none") for stated in values
             for citation in stated.get("citations") or () if citation}
    uncited = iter([stated.get("confidence", "none") for stated in values
                    if not any(stated.get("citations") or ())])
    graded = []
    for candidate in candidates:
        if candidate.get("match"):
            graded.append(candidate)
            continue
        grade = ""
        if candidate.get("kind") == "quoted_span" and values:
            start, end = candidate["locator"]
            grade = cited.get(f"{candidate['resource']}#{start}-{end}") or next(uncited, "")
        graded.append({**candidate, "match": grade or match})
    return graded


# ---------------------------------------------------------------------------
# A catalog
# ---------------------------------------------------------------------------


def upgrade_column(data: Dict[str, Any]) -> Dict[str, Any]:
    """One resolved column.

    - A catalog saved before an unconfirmed quote was told apart from a conflict keeps
      the taken claim's note among its conflicts, and each claim's as ``conflict``: they
      are its ``link_unconfirmed``, and each claim's ``unconfirmed``.
    - One saved before claims said whether they agree tells only the corroborators
      apart: a claim not taken agrees when it corroborates, and differs otherwise.
    """
    conflicts = list(data.get("conflicts") or [])
    note = next((m for m in conflicts if m.startswith(_UNCONFIRMED_NOTE)), None)
    alternatives = [_claim(claim) for claim in data.get("alternatives") or []]
    if data.get("link_method") != "contested":
        corroborators = data.get("corroborated_by") or []
        alternatives = [claim if "agrees" in claim
                        else {**claim, "agrees": claim.get("evidence") in corroborators}
                        for claim in alternatives]
    return {
        **data,
        "link_unconfirmed": data.get("link_unconfirmed") or note,
        "conflicts": [m for m in conflicts if not m.startswith(_UNCONFIRMED_NOTE)],
        "alternatives": alternatives,
    }


def _claim(claim: Dict[str, Any]) -> Dict[str, Any]:
    """A claim not taken, its note on an unconfirmed quote under the name it has now."""
    if "conflict" not in claim:
        return dict(claim)
    claim = dict(claim)
    note = claim.pop("conflict")
    claim.setdefault("unconfirmed", note)
    return claim


# ---------------------------------------------------------------------------
# A record, and the external lookups
# ---------------------------------------------------------------------------


def upgrade_field_value(data: Dict[str, Any]) -> Dict[str, Any]:
    """One field of a record.

    - A varying field saved before a record kept its values gets them back from the
      values it considered.
    - Each value considered says what it is to the record, its ``role``; one saved
      before roles were kept is read off the record's citation and value: chosen where
      the record cites it, the same where it gives the value the record holds, and not
      taken otherwise.
    - The lookup outcome that agreed with the files was called ``same``, and the one
      that gave a value the files left empty ``filled``.
    - A linked entry was once kept as its link alone.
    """
    data = dict(data)
    if data.get("lookup") in _RENAMED_OUTCOMES:
        data["lookup"] = _RENAMED_OUTCOMES[data["lookup"]]
    if data.get("identifier"):
        data["identifier"] = [upgrade_linked_entry(entry) for entry in data["identifier"]]
    if data.get("status") == "varies" and data.get("value") is None:
        data = _with_values(data)
    considered = data.get("considered") or []
    if any(isinstance(option, dict) and not option.get("role") for option in considered):
        data["considered"] = _with_roles(data, considered)
    return data


def _with_values(data: Dict[str, Any]) -> Dict[str, Any]:
    """A varying field saved without its values, with them: what the field holds, as
    extraction would have written it from the values it considered."""
    # Imported here: the record module reads its old files through this one.
    from metasource.extract.arbiter import Candidate
    from metasource.extract.record import FieldValue

    offered = tuple(
        Candidate(c["value"], c.get("citation") or "", c["support"],
                  tuple(c.get("evidence") or ()), c.get("match") or "none")
        for c in data.get("considered") or [] if "support" in c and "value" in c
    )
    if not offered:
        return data
    held = FieldValue.varying(data["field"], reason=data.get("reason", ""),
                              considered=offered, settled_by=data.get("settled_by", ""))
    return {**data, "value": held.value, "evidence": held.evidence,
            "citation": held.citation, "match": held.match, "support": held.support,
            "assurance": held.assurance}


def _with_roles(data: Dict[str, Any], considered: List[Any]) -> List[Any]:
    """The values a field considered, each with its role, read off the record's citation
    and value where it was not kept."""
    from metasource.extract.arbiter import same_value

    value = data.get("value")
    if value is None:
        held = set()
    elif data.get("status") == "varies" and isinstance(value, list):
        held = {same_value(item) for item in value}
    else:
        held = {same_value(value)}
    cited = str(data.get("citation") or "").split("; ")

    def role(option: Dict[str, Any]) -> str:
        if same_value(option.get("value")) not in held:
            return "not_taken"
        return "chosen" if option.get("citation") in cited else "same"

    return [{**option, "role": role(option)}
            if isinstance(option, dict) and not option.get("role") else option
            for option in considered]


def upgrade_linked_entry(data: Any) -> Any:
    """A registry entry a value was linked to; one a record saved before entries were
    kept is its link alone."""
    return {"uri": data} if isinstance(data, str) else data


def upgrade_looked_up_field(data: Dict[str, Any]) -> Dict[str, Any]:
    """One field of the external lookups: its outcome under the name it has now, and what
    the registries gave it."""
    data = dict(data)
    if data.get("outcome") in _RENAMED_OUTCOMES:
        data["outcome"] = _RENAMED_OUTCOMES[data["outcome"]]
    if data.get("found"):
        data["found"] = upgrade_field_value(data["found"])
    if data.get("identifier"):
        data["identifier"] = [upgrade_linked_entry(entry) for entry in data["identifier"]]
    return data


def upgrade_record(data: Dict[str, Any]) -> Dict[str, Any]:
    """A record — extracted, or final — with every value in the current shape. A
    ``routing`` an older record kept beside its values is dropped: the plan is its own
    file. A schema named under ``standard`` is named under ``schema``
    (:func:`with_schema_key`)."""
    data = {key: value for key, value in with_schema_key(data).items() if key != "routing"}
    if data.get("values"):
        data["values"] = {path: upgrade_field_value(value)
                          for path, value in data["values"].items()}
    if data.get("records"):
        data["records"] = {path: _upgrade_group(group) for path, group in data["records"].items()}
    return data


def _upgrade_group(group: Dict[str, Any]) -> Dict[str, Any]:
    """A repeating property's records, and its values shared by them, upgraded."""
    return {
        **group,
        **({"records": [{path: upgrade_field_value(value) for path, value in record.items()}
                        for record in group["records"]]} if group.get("records") else {}),
        **({"shared": {path: upgrade_field_value(value)
                       for path, value in group["shared"].items()}}
           if group.get("shared") else {}),
    }


def upgrade_lookups(data: Dict[str, Any]) -> Dict[str, Any]:
    """The external lookups, with every field in the current shape, and the schema named
    under ``schema`` (:func:`with_schema_key`)."""
    data = with_schema_key(data)
    if not data.get("fields"):
        return data
    return {**data, "fields": {path: upgrade_looked_up_field(looked)
                               for path, looked in data["fields"].items()}}


def upgrade_batch(data: Dict[str, Any]) -> Dict[str, Any]:
    """A batch's ``batch.json``, naming its schema under ``schema``
    (:func:`with_schema_key`)."""
    return with_schema_key(data)
