"""Tests for where an LLM role's model is served (metasource/config.py).

metasource names no host: ``.env`` defines endpoints under names of the user's own, and a
role is called on the one its settings name. What matters: a role's own choice beats
the global one, an endpoint never borrows another's key, neither an endpoint nor a model
is assumed,
and nothing is sent that only some servers accept unless asked for. Building a client
contacts nothing, so none of this reaches a server.
"""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from metasource import settings
from metasource.cli import route
from metasource.config import (
    Endpoint,
    create_llm,
    endpoint_names,
    llm_settings,
    named_endpoint,
)

LOCAL = {"LLM_ENDPOINT_LOCAL_URL": "http://localhost:8000/v1",
         "LLM_ENDPOINT_LOCAL_KEY": "local-key"}
CLUSTER = {"LLM_ENDPOINT_CLUSTER_URL": "https://cluster:8001/v1",
           "LLM_ENDPOINT_CLUSTER_KEY": "cluster-key"}


def environment(**values: str):
    """The environment with only ``values`` for the endpoint and model variables."""
    kept = {k: v for k, v in os.environ.items()
            if not k.startswith(("LLM_", settings.ENV_VAR))}
    return patch.dict(os.environ, {**kept, **values}, clear=True)


class NoProfile(unittest.TestCase):
    """Run with an empty settings folder, so no real profile names an endpoint."""

    def setUp(self):
        folder = patch.object(settings, "SETTINGS_DIR", Path(tempfile.mkdtemp()))
        folder.start()
        self.addCleanup(folder.stop)
        settings.select(None)
        self.addCleanup(settings.select, None)


def _endpoint_of(role):
    """The endpoint ``role`` calls, found as the pipeline finds it."""
    return named_endpoint(llm_settings(role).endpoint)


class EndpointTest(NoProfile):
    def test_a_role_picks_a_named_endpoint_and_the_others_keep_the_global_one(self):
        with environment(**LOCAL, **CLUSTER, LLM_ENDPOINT="local",
                         LLM_ENDPOINT_COLUMN_MATCHER="cluster"):
            self.assertEqual(_endpoint_of("column_matcher"),
                             Endpoint("https://cluster:8001/v1", "cluster-key"))
            # The other roles of the same stage keep the global one.
            self.assertEqual(_endpoint_of("tool_matcher"),
                             Endpoint("http://localhost:8000/v1", "local-key"))
            self.assertEqual(llm_settings("column_matcher").describe(),
                             "cluster:no model set @ T=0.0")

    def test_a_name_that_is_not_a_role_is_refused(self):
        with environment(), self.assertRaisesRegex(ValueError, "No LLM role 'source_matcher'"):
            llm_settings("source_matcher")

    def test_a_profile_picks_it_by_name_too(self):
        profile = Path(tempfile.mkdtemp()) / "p.yaml"
        profile.write_text("llm:\n  endpoint: cluster\n")
        settings.select(str(profile))
        with environment(**LOCAL, **CLUSTER):
            self.assertEqual(_endpoint_of("passage_reader").base_url, "https://cluster:8001/v1")

    def test_a_key_is_sent_only_to_its_own_endpoint(self):
        with environment(**LOCAL, LLM_ENDPOINT_CLUSTER_URL="https://cluster:8001/v1"):
            self.assertEqual(named_endpoint("cluster"),
                             Endpoint("https://cluster:8001/v1", None))

    def test_an_undefined_name_is_refused_with_the_defined_ones(self):
        with environment(**LOCAL, **CLUSTER):
            with self.assertRaisesRegex(ValueError, "No endpoint named 'nowhere'.*cluster"):
                named_endpoint("nowhere")

    def test_every_endpoint_is_named_and_none_is_assumed(self):
        """There is no unnamed endpoint: a base URL outside the naming scheme is not one."""
        with environment(**CLUSTER, LLM_BASE_URL="http://x/v1", LLM_API_KEY="k"):
            self.assertEqual(endpoint_names(), ["cluster"])
            self.assertIsNone(llm_settings("passage_reader").endpoint)
            with self.assertRaisesRegex(ValueError, "No endpoint is named.*Defined: cluster"):
                _endpoint_of("passage_reader")
            # `default` is a name like any other, defined or not.
            with self.assertRaisesRegex(ValueError, "No endpoint named 'default'"):
                named_endpoint("default")

    def test_the_flag_offers_the_defined_names_and_refuses_others(self):
        with environment(**LOCAL, **CLUSTER):
            parser = route.build_parser()
            args = parser.parse_args(
                ["--catalog", "c.json", "--column-matcher-endpoint", "cluster"])
            # A role no profile gives an endpoint has none, rather than a guessed one.
            self.assertEqual((args.column_matcher_endpoint, args.tool_matcher_endpoint),
                             ("cluster", None))
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser.parse_args(
                    ["--catalog", "c.json", "--column-matcher-endpoint", "nowhere"])


class CreateLLMTest(NoProfile):
    def test_a_model_is_required_and_named_in_the_error(self):
        with environment(**LOCAL):
            with self.assertRaisesRegex(ValueError, "No model is set"):
                create_llm(None, named_endpoint("local"))

    def test_the_client_calls_the_configured_endpoint(self):
        with environment(**LOCAL):
            chat = create_llm("some-model", named_endpoint("local"), 0.2)
        self.assertEqual(chat.model_name, "some-model")
        self.assertEqual(chat.openai_api_base, "http://localhost:8000/v1")
        self.assertFalse(chat.extra_body)       # nothing only some servers accept

    def test_thinking_is_sent_only_when_asked_for(self):
        with environment(**LOCAL, LLM_ENABLE_THINKING="false"):
            chat = create_llm("some-model", named_endpoint("local"))
        self.assertEqual(chat.extra_body, {"chat_template_kwargs": {"enable_thinking": False}})


if __name__ == "__main__":
    unittest.main()
