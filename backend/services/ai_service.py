import os
from pathlib import Path

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    OpenAI,
    RateLimitError,
)


# Resolve the backend-local .env independently of the current working directory.
BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
# Groq shut down llama-3.3-70b-versatile on 2026-08-16. The supported successor
# is the default; set GROQ_MODEL explicitly if you need to test another model.
MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
REQUEST_TIMEOUT_SECONDS = 30.0


class GroqServiceError(RuntimeError):
    """Base class for safe, user-facing Groq service errors."""


class GroqConfigurationError(GroqServiceError):
    """Raised when the required Groq configuration is missing."""


class GroqAuthenticationError(GroqServiceError):
    """Raised when Groq rejects the configured API key."""


class GroqRateLimitError(GroqServiceError):
    """Raised when the Groq account exceeds its request limit."""


class GroqRequestError(GroqServiceError):
    """Raised for timeouts, network failures, or other API errors."""


def query_model(prompt):
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise GroqConfigurationError(
            "GROQ_API_KEY is not set. Add it to backend/.env or the process environment."
        )

    client = OpenAI(
        api_key=api_key,
        base_url=GROQ_BASE_URL,
        timeout=REQUEST_TIMEOUT_SECONDS,
    )

    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[
                {
                    "role": "system",
                    "content": "You are a coding assistant that fixes Python errors.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
        )
    except AuthenticationError as exc:
        raise GroqAuthenticationError(
            "Groq authentication failed. Check the GROQ_API_KEY configuration."
        ) from exc
    except RateLimitError as exc:
        raise GroqRateLimitError(
            "Groq rate limit reached. Wait before retrying or check account limits."
        ) from exc
    except APITimeoutError as exc:
        raise GroqRequestError("The Groq request timed out.") from exc
    except APIConnectionError as exc:
        raise GroqRequestError("Could not connect to the Groq API.") from exc
    except APIError as exc:
        raise GroqRequestError("The Groq API returned an error.") from exc

    content = response.choices[0].message.content
    if content is None:
        raise GroqRequestError("The Groq API returned an empty response.")
    return content
