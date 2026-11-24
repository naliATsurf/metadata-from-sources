"""Settings profiles: which model each LLM role runs on, and the thresholds it decides by.

``.env`` is for what is secret or belongs to one machine: API keys, endpoints,
deployment variables. What a run is configured to *do* is neither, and is worth keeping
side by side, comparing and naming, so it goes in a profile, a YAML file in
``settings/``. Every setting has a built-in default in the code that declares it, so the
library runs with no profile at all; ``settings/template.yaml`` lists them. A profile
holds only what it changes::

    llm:
      model: my-model                   # LLM_MODEL
      column_matcher:                   # one role; template.yaml lists them all
        endpoint: cluster               # LLM_ENDPOINT_COLUMN_MATCHER; defined in .env
        model: my-stronger-model        # LLM_MODEL_COLUMN_MATCHER
        temperature: 0.0                # LLM_TEMPERATURE_COLUMN_MATCHER
    thresholds:
      router_read_all_max_passages: 20  # THRESHOLD_ROUTER_READ_ALL_MAX_PASSAGES
    route:                              # a command's switches and budgets
      llm: true                         # ROUTE_LLM; --no-llm

Every key is named after the environment variable it stands for. ``settings/default.yaml``
holds the choices every run shares, such as which model the roles run, and every other
profile builds on it; one can build on another instead, ``extends: <name>``, which itself
builds on ``default.yaml``. Profiles are merged key by key, so a role's model set in the
base stays unless the profile sets it again. A key a profile does not know is an error rather than
ignored, so a typo cannot quietly change nothing, and an API key cannot end up in a file
meant to be shared.

The profile in force is the one :func:`select` chose (a command's ``--settings``), else
``METASOURCE_SETTINGS``, else ``settings/default.yaml`` when it exists; each names a
profile in ``settings/`` or a path. Where a setting is also in the environment, the
environment wins, so a deployment configured through its environment keeps working, and
a warning names the setting the profile lost.

Like the environment, a profile is read when a value is asked for, so an edited file
takes effect on the next call.
"""

from __future__ import annotations

import os
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from metasource.llm_roles import MODEL_FIELDS, ROLES, STAGES, roles

#: Where profiles live; a profile here is selected by its file name alone.
SETTINGS_DIR = Path(__file__).resolve().parents[1] / "settings"

#: The environment variable that selects a profile when no command did.
ENV_VAR = "METASOURCE_SETTINGS"

#: The profile used when nothing selects one, and the one every other profile builds on.
DEFAULT_PROFILE = "default"

#: ``settings/template.yaml``: every setting, commented out at its built-in default, to copy
#: a profile from. It is not a profile, so it is not offered as one; :func:`render_template`
#: writes it.
TEMPLATE = "template"

_SUFFIXES = (".yaml", ".yml")
_selected: Optional[str] = None
_cache: Dict[Path, Tuple[float, Dict[str, Any]]] = {}


def select(profile: Optional[str]) -> None:
    """Put ``profile`` in force for this process; ``None`` hands the choice back to
    ``METASOURCE_SETTINGS`` and ``settings/default.yaml``.

    The profile is read and checked here, so a missing file or an unknown key fails
    when it is chosen rather than at the first lookup, midway through a run.
    """
    path = _selected_path(profile)
    if path:
        _load(path)
    global _selected
    _selected = profile


def profile_names() -> List[str]:
    """The profiles in :data:`SETTINGS_DIR`, by the names they are selected by."""
    return sorted(
        p.stem for p in SETTINGS_DIR.glob("*")
        if p.suffix in _SUFFIXES and p.stem != TEMPLATE
    )


def default_path() -> Optional[Path]:
    """``settings/default.yaml``, which every profile builds on, or None when it is missing."""
    for suffix in _SUFFIXES:
        path = SETTINGS_DIR / f"{DEFAULT_PROFILE}{suffix}"
        if path.is_file():
            return path
    return None


def profile_path() -> Optional[Path]:
    """The file of the profile in force, or ``None`` when there is none."""
    chosen = _selected or os.getenv(ENV_VAR) or None
    return _selected_path(chosen) if chosen else default_path()


def value(*keys: str) -> Any:
    """The value at ``keys`` in the profile in force — ``value("llm", "model")`` — or
    ``None`` when no profile sets it, and the built-in default applies."""
    path = profile_path()
    node: Any = _load(path) if path else {}
    for key in keys:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def setting(env_name: str, *keys: str) -> Any:
    """A setting from the environment, else from the profile in force.

    When both set it, the environment wins, and a warning says the profile's value was
    not used, since a profile that seems to change nothing is otherwise a puzzle. (Python
    shows each distinct warning once.)
    """
    from_env = os.getenv(env_name)
    if from_env is not None and from_env.strip():
        if value(*keys) is not None:
            warnings.warn(
                f"{env_name} in the environment overrides {'.'.join(keys)} in "
                f"{profile_path()}.", stacklevel=2,
            )
        return from_env.strip()
    return value(*keys)


def _selected_path(profile: Optional[str]) -> Optional[Path]:
    """The file a profile name or path stands for; ``ValueError`` when there is none."""
    if profile is None:
        return None
    if Path(profile).suffix.lower() in _SUFFIXES:
        path = Path(profile)
    else:
        path = next(
            (SETTINGS_DIR / f"{profile}{s}" for s in _SUFFIXES
             if (SETTINGS_DIR / f"{profile}{s}").is_file()),
            SETTINGS_DIR / f"{profile}.yaml",
        )
    if not path.is_file():
        raise ValueError(
            f"No settings profile {profile!r}: pass the path to a .yaml file, or one of "
            f"{', '.join(profile_names()) or 'none'} in {SETTINGS_DIR}."
        )
    return path


def _load(path: Path, chain: Tuple[Path, ...] = ()) -> Dict[str, Any]:
    """The profile at ``path``, laid over the one it ``extends`` — ``default.yaml`` when it
    names none."""
    path = path.resolve()
    if path in chain:
        raise ValueError(
            f"{path}: profiles extend each other in a circle: "
            f"{' -> '.join(p.stem for p in (*chain, path))}."
        )
    data = dict(_read(path))
    base = data.pop("extends", None)
    if base is None:
        default = default_path()
        if default is None or path == default.resolve():
            return data
        return _merge(_load(default, (*chain, path)), data)
    try:
        if Path(base).suffix.lower() in _SUFFIXES:     # a path, from this profile's folder
            base_path = path.parent / base
            if not base_path.is_file():
                raise ValueError(f"No settings profile at {base_path}.")
        else:
            base_path = _selected_path(base)
    except ValueError as error:
        raise ValueError(f"{path}: extends {base!r}, but: {error}") from error
    return _merge(_load(base_path, (*chain, path)), data)


def _merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    """``over`` laid on ``base`` key by key; a key ``over`` leaves empty keeps the base's."""
    merged = dict(base)
    for key, node in over.items():
        if node is None:
            continue
        if isinstance(node, dict) and isinstance(base.get(key), dict):
            node = _merge(base[key], node)
        merged[key] = node
    return merged


def _read(path: Path) -> Dict[str, Any]:
    """One profile file as written, checked; re-read only when the file has changed."""
    modified = path.stat().st_mtime
    cached = _cache.get(path)
    if cached and cached[0] == modified:
        return cached[1]
    data = yaml.safe_load(path.read_text()) or {}
    _check(path, data)
    _cache[path] = (modified, data)
    return data


def _check(path: Path, data: Any) -> None:
    """Refuse a key the profile does not know, naming the file, the key and the ones it does."""
    # Imported here: both modules read their settings through this one.
    from metasource.run_settings import RUN_SETTINGS
    from metasource.thresholds import Thresholds

    keys = [r.key for r in ROLES]
    thresholds = list(Thresholds.__dataclass_fields__)
    sections = ["extends", "llm", "thresholds", *RUN_SETTINGS]

    def refuse(where: str, key: Any, known: List[str]) -> None:
        raise ValueError(f"{path}: unknown setting {where}{key}; known: {', '.join(known)}.")

    def mapping(where: str, node: Any) -> Dict[str, Any]:
        if node is None:
            return {}
        if not isinstance(node, dict):
            raise ValueError(f"{path}: {where.rstrip('.') or 'the file'} must be a mapping.")
        return node

    top = mapping("", data)
    for key in top:
        if key not in sections:
            refuse("", key, sections)
    if "extends" in top and not isinstance(top["extends"], str):
        raise ValueError(f"{path}: extends names one profile, by name or path.")
    llm = mapping("llm.", top.get("llm"))
    for key, node in llm.items():
        if key in keys:
            for field in mapping(f"llm.{key}.", node):
                if field not in MODEL_FIELDS:
                    refuse(f"llm.{key}.", field, list(MODEL_FIELDS))
        elif key not in ("endpoint", "model"):
            refuse("llm.", key, ["endpoint", "model", *keys])
    for key in mapping("thresholds.", top.get("thresholds")):
        if key not in thresholds:
            refuse("thresholds.", key, thresholds)
    for command, known in RUN_SETTINGS.items():
        for key in mapping(f"{command}.", top.get(command)):
            if key not in known:
                refuse(f"{command}.", key, list(known))


def render_template() -> str:
    """``settings/template.yaml``: every setting a profile can hold, commented out at its
    built-in default, written from :mod:`metasource.llm_roles`,
    :class:`~metasource.thresholds.Thresholds` and :mod:`metasource.run_settings` so that
    it cannot fall behind them.

    ``python -m metasource.settings`` rewrites the file, and a test fails until it does.
    """
    from metasource.run_settings import RUN_SETTINGS
    from metasource.run_settings import env_name as run_env_name
    from metasource.thresholds import CATALOG, EXTRACT, ROUTER, specs

    lines = [
        "# Every setting a profile can hold, each commented out at its built-in default.",
        "# Written by `python -m metasource.settings` from the code that declares them; edit",
        "# the code, not this file.",
        "#",
        "# Copy the lines you change into a profile, settings/<name>.yaml, and select it with",
        "# `--settings <name>` or METASOURCE_SETTINGS=<name>. Every profile builds on",
        "# settings/default.yaml, the one used when none is chosen. Each key is named after the",
        "# environment variable it stands for, and that variable, when set, still wins. An",
        "# endpoint is chosen here by name and defined in .env, as LLM_ENDPOINT_<NAME>_URL and",
        "# LLM_ENDPOINT_<NAME>_KEY.",
        "",
        "llm:",
        "  # endpoint:                       # LLM_ENDPOINT: a name .env defines",
        "  # model:                          # LLM_MODEL: the model every role runs",
        "  #",
        "  # Each LLM role can run on a model of its own; one left unset runs on the above.",
    ]
    for command, stage in STAGES.items():
        noun = "role" if len(roles(command)) == 1 else "roles"
        lines += ["", f"  # {stage}: the {noun} `{command} --llm` runs"]
        for r in roles(command):
            temperature = f"temperature: {r.temperature}"
            lines += [
                "",
                *_wrap(f"{r.title}: {r.decides[0].lower()}{r.decides[1:]} {r.wants}", "  # "),
                f"  # {r.key}:",
                f"  #   endpoint:{'':<21}# {r.variable('endpoint')}; unset, llm.endpoint",
                f"  #   model:{'':<24}# {r.variable('model')}; unset, llm.model",
                f"  #   {temperature:<30}# {r.variable('temperature')}",
            ]
    lines += ["", "thresholds:"]
    for stage in (CATALOG, ROUTER, EXTRACT):
        lines.append(f"  # {stage}")
        for spec in specs(stage):
            entry = f"{spec.name}: {spec.default}"
            lines.append(f"  # {entry:<44}# {spec.metadata['label']}")
        lines.append("")
    lines += [
        "# Each command's switches and budgets: the defaults of its flags. A flag given on the",
        "# command line still wins for that run; a switch has a --no- form.",
    ]
    for command, known in RUN_SETTINGS.items():
        lines += ["", f"{command}:"]
        for name, spec in known.items():
            default = str(spec.default).lower() if isinstance(spec.default, bool) else spec.default
            lines += [
                f"  # {name}: {default}",
                *_wrap(", ".join(filter(None, [spec.flag, run_env_name(command, name)]))
                       + f": {spec.help}", "  #   "),
            ]
    return "\n".join(lines).rstrip() + "\n"


def _wrap(text: str, prefix: str, width: int = 88) -> List[str]:
    """``text`` as comment lines of at most ``width`` characters, each behind ``prefix``."""
    import textwrap

    return [prefix + line for line in textwrap.wrap(text, width - len(prefix))]


if __name__ == "__main__":
    template = SETTINGS_DIR / f"{TEMPLATE}.yaml"
    template.write_text(render_template())
    print(f"wrote {template}")
