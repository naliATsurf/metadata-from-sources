"""A live check that the configured model endpoint answers.

It contacts a real server with a real key, so it never runs as part of the unit suite:
it runs only when asked for, with ``METASOURCE_CONNECTION_TESTS=1``. It asks the
endpoint for its model list, which every OpenAI-compatible server serves at
``<its base URL>/models``, and checks that the configured model is on it.
"""

import os
import unittest

import requests

from metasource.config import llm_settings, named_endpoint

#: Set to 1 to run the tests here; they are skipped otherwise.
OPT_IN = "METASOURCE_CONNECTION_TESTS"


@unittest.skipUnless(
    os.getenv(OPT_IN) == "1",
    f"contacts the live endpoint; run with {OPT_IN}=1",
)
class EndpointConnectionTest(unittest.TestCase):
    def test_the_endpoint_lists_the_configured_model(self):
        configured = llm_settings("column_matcher")
        if not configured.endpoint or not configured.model:
            self.skipTest("no endpoint or model is named")
        endpoint, model = named_endpoint(configured.endpoint), configured.model
        headers = {"Authorization": f"Bearer {endpoint.api_key}"} if endpoint.api_key else {}
        response = requests.get(f"{endpoint.base_url.rstrip('/')}/models",
                                headers=headers, timeout=10)
        self.assertEqual(response.status_code, 200, response.text[:200])
        served = [entry.get("id") for entry in response.json().get("data", [])]
        self.assertIn(model, served)


if __name__ == "__main__":
    unittest.main()
