import os
import unittest
from unittest.mock import Mock, patch

import httpx
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    RateLimitError,
)

from services import ai_service


def api_error(error_type, status_code):
    request = httpx.Request("POST", ai_service.GROQ_BASE_URL + "/chat/completions")
    response = httpx.Response(status_code, request=request)
    return error_type("mock API error", response=response, body={})


class QueryModelTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.response = Mock()
        self.response.choices = [Mock(message=Mock(content="fixed code"))]
        self.client.chat.completions.create.return_value = self.response
        self.openai_constructor = patch.object(
            ai_service, "OpenAI", return_value=self.client
        )
        self.mock_openai = self.openai_constructor.start()
        self.addCleanup(self.openai_constructor.stop)
        self.key_patch = patch.dict(os.environ, {"GROQ_API_KEY": "test-key"})
        self.key_patch.start()
        self.addCleanup(self.key_patch.stop)

    def test_successful_groq_response(self):
        self.assertEqual(ai_service.query_model("fix this"), "fixed code")
        self.mock_openai.assert_called_once_with(
            api_key="test-key",
            base_url="https://api.groq.com/openai/v1",
            timeout=30.0,
        )
        kwargs = self.client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], ai_service.MODEL)
        self.assertEqual(kwargs["temperature"], 0.2)
        self.assertEqual(kwargs["messages"][1]["content"], "fix this")

    def test_missing_api_key(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ai_service.GroqConfigurationError):
                ai_service.query_model("fix this")
        self.mock_openai.assert_not_called()

    def test_authentication_error_is_sanitized(self):
        self.client.chat.completions.create.side_effect = api_error(
            AuthenticationError, 401
        )
        with self.assertRaisesRegex(
            ai_service.GroqAuthenticationError, "authentication failed"
        ) as caught:
            ai_service.query_model("fix this")
        self.assertNotIn("test-key", str(caught.exception))

    def test_rate_limit_error(self):
        self.client.chat.completions.create.side_effect = api_error(RateLimitError, 429)
        with self.assertRaises(ai_service.GroqRateLimitError):
            ai_service.query_model("fix this")

    def test_timeout_error(self):
        request = httpx.Request("POST", ai_service.GROQ_BASE_URL)
        self.client.chat.completions.create.side_effect = APITimeoutError(request=request)
        with self.assertRaisesRegex(ai_service.GroqRequestError, "timed out"):
            ai_service.query_model("fix this")

    def test_network_error(self):
        request = httpx.Request("POST", ai_service.GROQ_BASE_URL)
        self.client.chat.completions.create.side_effect = APIConnectionError(
            request=request
        )
        with self.assertRaisesRegex(ai_service.GroqRequestError, "connect"):
            ai_service.query_model("fix this")


if __name__ == "__main__":
    unittest.main()
