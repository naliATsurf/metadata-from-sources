"""Flags the commands share, and the pipeline objects they build.

Defined once because they are the same choices in every entry point: the eval harness
grades what the router command runs, so a flag added here reaches both rather than being
restated and drifting.

An option group is part of the surface, not decoration: ``--help`` prints the groups, and
the app builds its form from them.
"""

from __future__ import annotations

import argparse
import itertools
from threading import Lock
from typing import Callable, Dict, List, Optional, Sequence

from rich.console import Console

from metasource import settings
from metasource.config import LLMSettings, endpoint_names, llm_settings
from metasource.llm_roles import Role, role, roles
from metasource.run_settings import RUN_SETTINGS, run_setting
from metasource.pipelines.models import (
    Arbitration,
    Judges,
    Log,
    ModelCall,
    Readers,
    TermChoosing,
    build_arbiter,
    build_judges,
    build_readers,
    build_term_chooser,
)

def console_log(console: Console) -> Log:
    """Print each model call as one block once it is done — its prompt, then its reply
    or its error — numbered in the order the calls were sent, under the role that made
    it; and a line when it is sent, so a call still waiting shows. What ``--debug``
    shows.

    Calls a role makes at once finish in any order. A block is printed whole, under a
    lock, so two calls' text never mix, and its number says which sent line it answers.
    The lock is held only to print, never while a call waits for its model.
    """
    lock = Lock()
    numbering = itertools.count(1)
    numbers: Dict[int, int] = {}

    def log(call: ModelCall) -> None:
        with lock:
            if not call.done:
                numbers[call.id] = next(numbering)
            title = f"LLM call #{numbers.get(call.id, '?')} · {role(call.role).title.lower()}"
            if not call.done:
                console.print(f"→ {title}: sent", style="dim", highlight=False)
                return
            numbers.pop(call.id, None)
            console.rule(f"[yellow]{title}: prompt")
            console.print(call.prompt, style="dim")
            if call.error is not None:
                console.rule(f"[red]{title}: error")
                console.print(call.error)
            else:
                console.rule(f"[green]{title}: response")
                console.print(call.response)

    return log


def add_settings_option(parser: argparse.ArgumentParser) -> None:
    """``--settings``: the profile a run's model and threshold defaults come from.

    Declared here so ``--help`` and the reference list it, but acted on by
    :func:`parse_args` before the parser is built, since the model options' defaults
    are read from the profile it names.
    """
    names = ", ".join(settings.profile_names()) or "none yet"
    parser.add_argument("--settings", metavar="PROFILE", default=None,
                        help=f"settings profile to run with: a name in settings/ ({names}) "
                             "or the path to a .yaml file. The model and threshold defaults "
                             "come from it; without it, METASOURCE_SETTINGS, else "
                             "settings/default.yaml")


def parse_args(
    build_parser: Callable[[], argparse.ArgumentParser], argv: Optional[Sequence[str]]
) -> argparse.Namespace:
    """Select the profile ``--settings`` names, then parse with the defaults it gives."""
    peek = argparse.ArgumentParser(add_help=False)
    peek.add_argument("--settings")
    try:
        settings.select(peek.parse_known_args(argv)[0].settings)
    except ValueError as error:
        build_parser().error(str(error))
    return build_parser().parse_args(argv)


def model_group(r: Role) -> str:
    """The title of the option group holding one role's model: ``Column matcher model``."""
    return f"{r.title} model"


def model_groups(command: str) -> List[str]:
    """The model option groups ``command`` has, one per role its ``--llm`` runs."""
    return [model_group(r) for r in roles(command)]


def add_model_options(parser: argparse.ArgumentParser, command: str) -> None:
    """One option group per LLM role ``command`` runs: the role's endpoint, model and
    temperature, as ``--<role>-endpoint`` and so on, each defaulting to its configuration.

    Generated from :mod:`metasource.llm_roles`, so a role's flags carry the name it has
    in a profile (``llm.<role>``) and the environment (``LLM_MODEL_<ROLE>``). The defaults
    are read here, so ``--help`` and the app's form show what a run would actually use and
    an override is visibly an override. An endpoint is chosen by the name ``.env``
    defines it under; its address and key never pass through a flag.
    """
    defined = endpoint_names()
    for r in roles(command):
        configured = llm_settings(r.key)
        chosen = configured.endpoint
        # The endpoints .env defines; a profile's choice .env does not define stays
        # offered, so it shows as the default, and the run says what is missing.
        endpoints = list(dict.fromkeys([*defined, *([chosen] if chosen else [])]))
        group = parser.add_argument_group(
            model_group(r),
            f"{r.decides} {r.wants} Each defaults to llm.{r.key} in the settings "
            "profile, else llm.endpoint and llm.model.",
        )
        flag, name = f"--{r.key.replace('_', '-')}", r.title.lower()
        group.add_argument(f"{flag}-endpoint", metavar="NAME", choices=endpoints,
                           default=chosen,
                           help=f"where the {name}'s model is served: an endpoint .env "
                                "defines as LLM_ENDPOINT_<NAME>_URL "
                                f"(default: {chosen or 'none named'})")
        group.add_argument(f"{flag}-model", metavar="MODEL", default=configured.model,
                           help=f"the {name}'s model, as its endpoint names it "
                                f"(default: {configured.model or 'none set'})")
        group.add_argument(f"{flag}-temperature", metavar="T", type=float,
                           default=configured.temperature,
                           help=f"the {name}'s sampling temperature "
                                f"(default: {configured.temperature})")


def models_from_args(args: argparse.Namespace, command: str) -> Dict[str, LLMSettings]:
    """The model each of ``command``'s roles runs, as its flags give it."""
    return {
        r.key: llm_settings(
            r.key,
            endpoint=getattr(args, f"{r.key}_endpoint"),
            model=getattr(args, f"{r.key}_model"),
            temperature=getattr(args, f"{r.key}_temperature"),
        )
        for r in roles(command)
    }


def add_run_setting(group, command: str, name: str, *, help: str, **kwargs) -> None:
    """A flag whose default a settings profile gives, under ``<command>.<name>``
    (:mod:`metasource.run_settings`).

    The default is read here, so ``--help`` and the app's form show what a run would do.
    A switch gets an ``--no-`` form, so one run can turn off what a profile turned on.
    """
    spec = RUN_SETTINGS[command][name]
    default = run_setting(command, name)
    where = f"set in a profile as {command}.{name}"
    if isinstance(spec.default, bool):
        # BooleanOptionalAction adds "(default: …)" to the help itself.
        group.add_argument(spec.flag, action=argparse.BooleanOptionalAction,
                           default=default, help=f"{help} ({where})", **kwargs)
    else:
        group.add_argument(spec.flag, type=int, default=default,
                           help=f"{help} ({where}; default: {default})", **kwargs)


def add_call_options(group) -> None:
    """How the router's LLM roles are called — shared by the route command and the eval."""
    add_run_setting(group, "route", "llm_workers", metavar="N",
                    help="issue the LLM roles' calls N at a time. A self-hosted endpoint "
                         "batches concurrent requests internally, so this is usually the "
                         "largest win on a slow model")
    add_run_setting(group, "route", "llm_batch",
                    help="ask about many fields per call. --no-llm-batch asks about one "
                         "field per call: slower, but each field is judged independently, "
                         "the comparison worth running against a labeled sheet")
    group.add_argument("--refresh-tool-cache", action="store_true",
                       help="ask the tool matcher again instead of reusing its saved "
                            "answers, and save the new answers in their place")


def judges_from_args(
    args: argparse.Namespace, console: Optional[Console] = None
) -> Judges:
    """The router's judges as the flags describe them (:mod:`metasource.pipelines.models`)."""
    debug = getattr(args, "debug", False) and console is not None
    return build_judges(
        enabled=args.llm,
        batch=args.llm_batch,
        workers=args.llm_workers,
        refresh_tool_cache=getattr(args, "refresh_tool_cache", False),
        models=models_from_args(args, "route"),
        log=console_log(console) if debug else None,
    )


def readers_from_args(
    args: argparse.Namespace, console: Optional[Console] = None
) -> Readers:
    """The catalog resolver's roles as the flags describe them."""
    debug = getattr(args, "debug", False) and console is not None
    return build_readers(
        enabled=args.llm,
        models=models_from_args(args, "resolve"),
        log=console_log(console) if debug else None,
    )


def term_chooser_from_args(
    args: argparse.Namespace, console: Optional[Console] = None
) -> TermChoosing:
    """The external lookup's term chooser as the flags describe it."""
    debug = getattr(args, "debug", False) and console is not None
    return build_term_chooser(
        enabled=args.llm,
        models=models_from_args(args, "external-lookup"),
        log=console_log(console) if debug else None,
    )


def arbiter_from_args(
    args: argparse.Namespace, console: Optional[Console] = None
) -> Arbitration:
    """Extraction's arbiter as the flags describe it."""
    debug = getattr(args, "debug", False) and console is not None
    return build_arbiter(
        enabled=args.llm,
        models=models_from_args(args, "extract"),
        log=console_log(console) if debug else None,
    )
