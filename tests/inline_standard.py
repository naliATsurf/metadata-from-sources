"""A standard written in a test, rather than as a YAML file."""

from typing import Any, Tuple, Union, get_args, get_origin

from metasource.standards import FieldSpec, Standard, _type_name


def inline_standard(name: str, **fields: Tuple[Any, str]) -> Standard:
    """A standard of ``fields`` in order, each its type and its description:
    ``title=(str, "The title")`` is required, ``count=(Optional[int], "…")`` is not."""
    specs = []
    for path, (annotation, description) in fields.items():
        optional = get_origin(annotation) is Union and type(None) in get_args(annotation)
        base = next(a for a in get_args(annotation) if a is not type(None)) if optional \
            else annotation
        specs.append(FieldSpec(
            path=path, description=description,
            type=f"Optional[{_type_name(base)}]" if optional else _type_name(base),
            required=not optional, annotation=annotation,
        ))
    return Standard(name, tuple(specs))
