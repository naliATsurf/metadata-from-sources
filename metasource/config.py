"""
Which model each LLM role runs, and where it is served.

metasource speaks one protocol to models: the OpenAI-style chat completions API, which
self-hosted servers (vLLM, TGI, Ollama, llama.cpp) and hosted services alike serve. It
names no host. ``.env`` says where endpoints are, each under a name you choose, and the
settings profile says which endpoint and model each role uses.

In ``.env`` — where the models are served, which is secret or particular to a machine:

``LLM_ENDPOINT_<NAME>_URL``, ``LLM_ENDPOINT_<NAME>_KEY``
    An endpoint under a name of your choosing: its base URL, e.g.
    ``http://localhost:8000/v1``, and its key if it asks for one. ``LLM_ENDPOINT_LOCAL_URL``
    defines the endpoint named ``local``. A key is sent only to its own endpoint.
``LLM_ENABLE_THINKING``
    ``true`` or ``false``, sent as the chat template's ``enable_thinking`` for reasoning
    models served by vLLM or SGLang. Unset, nothing is sent, which any server accepts.

In a settings profile (:mod:`metasource.settings`) — which endpoint and model each role
uses:

``llm.endpoint``, ``llm.model`` (``LLM_ENDPOINT``, ``LLM_MODEL``)
    The endpoint, by name, and the model every role uses unless it names its own.
    ``settings/default.yaml`` is where they usually are. Neither has a built-in default:
    an endpoint and a model are named, not assumed.
``llm.<role>.endpoint``, ``.model``, ``.temperature`` (``LLM_ENDPOINT_<ROLE>``, …)
    One role's own, for each role in :mod:`metasource.llm_roles`.

A role's own setting beats the global one, a variable beats the profile, and a
``--<role>-endpoint``, ``--<role>-model`` or ``--<role>-temperature`` flag beats both for
the command it is given to.

Every value is read when it is asked for, not at import, so setting one at runtime — a
UI offering a model picker, a test fixing a temperature — takes effect on the next call.
"""
import os
import re
from dataclasses import dataclass
from typing import Any, List, Optional

from dotenv import load_dotenv

from metasource.llm_roles import role as registered_role
from metasource.settings import setting

load_dotenv()


# =============================================================================
# THE ROLES THAT CALL A MODEL
# =============================================================================
#
# The roles want different models: the column matcher weighs a whole catalog and wants a
# strong one, while the claim comparer only compares short descriptions. Each therefore
# resolves its own endpoint, model and temperature, in this order:
#
#   1. an explicit argument (a --<role>-endpoint / -model / -temperature flag)
#   2. the role's own setting: LLM_<FIELD>_<ROLE>, else llm.<role>.<field>
#   3. the global LLM_ENDPOINT / LLM_MODEL (or llm.endpoint / llm.model), else the
#      role's default temperature, declared with the role in metasource/llm_roles.py

@dataclass(frozen=True)
class LLMSettings:
    """The model one role runs, at what temperature, and on which endpoint, by name —
    ``None`` while none is named."""

    model: Optional[str]
    temperature: float
    endpoint: Optional[str] = None

    def describe(self) -> str:
        """A short label naming the model, for output that records what ran."""
        where = f"{self.endpoint}:" if self.endpoint else ""
        return f"{where}{self.model or 'no model set'} @ T={self.temperature}"


@dataclass(frozen=True)
class Endpoint:
    """Where a role's model is served: an OpenAI-compatible base URL, and its key."""

    base_url: str
    api_key: Optional[str]


def default_model() -> Optional[str]:
    """``LLM_MODEL``, else ``llm.model`` in the settings profile, else None."""
    return setting("LLM_MODEL", "llm", "model") or None


def _role_setting(field: str, role: Optional[str]) -> Any:
    """``LLM_<FIELD>_<ROLE>``, else ``llm.<role>.<field>`` in the settings profile, or
    None when neither is set or there is no role."""
    if not role:
        return None
    return setting(registered_role(role).variable(field), "llm", role, field.lower())


def default_endpoint() -> Optional[str]:
    """``LLM_ENDPOINT``, else ``llm.endpoint`` in the settings profile: the name of the
    endpoint every role uses unless it names its own, or None when none is named."""
    return setting("LLM_ENDPOINT", "llm", "endpoint") or None


def llm_settings(
    role: Optional[str] = None,
    *,
    endpoint: Optional[str] = None,
    model: Optional[str] = None,
    temperature: Optional[float] = None,
) -> LLMSettings:
    """Resolve which endpoint and model ``role`` uses, and at what temperature.

    :param role: A role's key in :mod:`metasource.llm_roles`, e.g. ``"column_matcher"``.
        Omit for the global setting.
    :param endpoint: Explicit endpoint name, overriding any configuration.
    :param model: Explicit model name, overriding any configuration.
    :param temperature: Explicit temperature, overriding any configuration.
    :returns: The resolved :class:`LLMSettings`; its model and its endpoint are None
        when none is named.
    :raises ValueError: When ``role`` is not a registered role.
    """
    resolved_endpoint = (
        endpoint or _role_setting("ENDPOINT", role) or default_endpoint()
    )
    resolved_model = model or _role_setting("MODEL", role) or default_model()
    if temperature is None:
        configured = _role_setting("TEMPERATURE", role)
        if configured is not None:
            temperature = float(configured)
        else:
            temperature = registered_role(role).temperature if role else 0.0
    return LLMSettings(
        model=resolved_model, temperature=temperature, endpoint=resolved_endpoint
    )


#: An endpoint's name as it is written into its variables: ``LLM_ENDPOINT_<NAME>_URL``.
_ENDPOINT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_ENDPOINT_URL = re.compile(r"LLM_ENDPOINT_([A-Z0-9_]+)_URL")


def endpoint_names() -> List[str]:
    """The endpoints ``.env`` defines by name, from their ``LLM_ENDPOINT_<NAME>_URL``."""
    return sorted(
        match.group(1).lower()
        for name, value in os.environ.items()
        if (match := _ENDPOINT_URL.fullmatch(name)) and value.strip()
    )


def named_endpoint(name: Optional[str]) -> Endpoint:
    """The endpoint called ``name``.

    Read from the environment only: an endpoint belongs to a machine, and its key is a
    secret, so neither is ever in a profile. Each endpoint's key is its own, so a key is
    never sent to another host.

    :raises ValueError: When no name is given, the name is not a valid one, or ``.env``
        does not define it — each naming the endpoints ``.env`` does define.
    """
    def read(variable: str) -> Optional[str]:
        return (os.getenv(variable) or "").strip() or None

    defined = ", ".join(endpoint_names()) or "none"
    if not name:
        raise ValueError(
            "No endpoint is named. Define one in .env as LLM_ENDPOINT_<NAME>_URL, and "
            f"name it as llm.endpoint in a settings profile. Defined: {defined}."
        )
    if not _ENDPOINT_NAME.fullmatch(name):
        raise ValueError(
            f"{name!r} is not an endpoint name: use letters, digits, - and _."
        )
    variable = f"LLM_ENDPOINT_{name.upper().replace('-', '_')}"
    url = read(f"{variable}_URL")
    if not url:
        raise ValueError(
            f"No endpoint named {name!r}: set {variable}_URL in .env. Defined: {defined}."
        )
    return Endpoint(base_url=url, api_key=read(f"{variable}_KEY"))


def create_llm(
    model: Optional[str],
    endpoint: Endpoint,
    temperature: float = 0.0,
    **kwargs: Any,
) -> Any:
    """A chat model for ``model`` on an OpenAI-compatible endpoint.

    :param model: The model's name, as the endpoint spells it.
    :param endpoint: Where it is served, as :func:`named_endpoint` gives it.
    :param temperature: Sampling temperature.
    :param kwargs: Additional arguments for the chat model's constructor.
    :raises ValueError: When no model is named.
    """
    from langchain_openai import ChatOpenAI     # lazy: only a run that calls a model needs it

    if not model:
        raise ValueError(
            "No model is set. Name one as llm.model in a settings profile "
            "(settings/template.yaml lists every setting), or set LLM_MODEL."
        )
    thinking = (os.getenv("LLM_ENABLE_THINKING") or "").strip().lower()
    if thinking:
        extra_body = dict(kwargs.pop("extra_body", None) or {})
        template = dict(extra_body.get("chat_template_kwargs") or {})
        template["enable_thinking"] = thinking == "true"
        kwargs["extra_body"] = {**extra_body, "chat_template_kwargs": template}
    return ChatOpenAI(
        model=model,
        temperature=temperature,
        base_url=endpoint.base_url,
        # A server that asks for no key still needs the client to send one.
        api_key=endpoint.api_key or "none",
        **kwargs,
    )
