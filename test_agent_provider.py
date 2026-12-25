"""Provider response and failure handling tests; no live credentials are used."""
import unittest
from unittest.mock import patch

import httpx

import agent
from server import find_llm_error


class StubResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload
        self.is_error = status_code >= 400

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class StubClient:
    def __init__(self, result):
        self.result = result

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def post(self, *_args, **_kwargs):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, result):
        with patch.dict("os.environ", {
            "LLM_BASE_URL": "https://provider.example/v1",
            "LLM_API_KEY": "test-key-not-real",
            "LLM_MODEL": "test-model",
        }):
            with patch.object(agent.httpx, "AsyncClient", return_value=StubClient(result)):
                return await agent.llm([{"role": "user", "content": "hello"}], [])

    async def test_parses_openai_compatible_message_and_usage(self):
        response = StubResponse(payload={
            "choices": [{"message": {"role": "assistant", "content": "Hello"}}],
            "usage": {"prompt_tokens": 1},
        })
        message, usage = await self.request(response)
        self.assertEqual(message["content"], "Hello")
        self.assertEqual(usage, {"prompt_tokens": 1})

    async def test_maps_provider_statuses_to_safe_errors(self):
        expected = {
            401: "invalid_credentials",
            429: "rate_limited",
            404: "model_or_endpoint_not_found",
            503: "provider_unavailable",
        }
        for status, code in expected.items():
            with self.subTest(status=status):
                with self.assertRaises(agent.LLMError) as raised:
                    await self.request(StubResponse(status_code=status))
                self.assertEqual(raised.exception.code, code)
                self.assertNotIn("test-key-not-real", raised.exception.public_message)

    async def test_maps_timeout_and_malformed_response(self):
        with self.assertRaises(agent.LLMError) as timeout:
            await self.request(httpx.ReadTimeout("request timed out"))
        self.assertEqual(timeout.exception.code, "provider_timeout")

        with self.assertRaises(agent.LLMError) as malformed:
            await self.request(StubResponse(payload={"choices": []}))
        self.assertEqual(malformed.exception.code, "invalid_provider_response")

    async def test_missing_provider_configuration_is_actionable_without_exposing_values(self):
        with patch.dict("os.environ", {
            "LLM_BASE_URL": "",
            "LLM_API_KEY": "",
            "LLM_MODEL": "",
        }):
            self.assertFalse(agent.validate_llm_config())
            with self.assertRaises(agent.LLMError) as raised:
                await agent.llm([{"role": "user", "content": "hello"}], [])
        self.assertEqual(raised.exception.code, "missing_configuration")
        self.assertIn("LLM_API_KEY", raised.exception.public_message)
        self.assertNotIn("test-key-not-real", raised.exception.public_message)

    def test_finds_provider_errors_wrapped_by_async_task_groups(self):
        error = agent.LLMError("rate_limited", "Please retry later.")
        wrapped = ExceptionGroup("async transport failure", [
            ExceptionGroup("stream cleanup failure", [error]),
        ])
        self.assertIs(find_llm_error(wrapped), error)


if __name__ == "__main__":
    unittest.main()
