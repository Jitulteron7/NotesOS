"""The AI model that writes the notes: any company Pydantic AI supports, one structured call at a time.

`model` in config.yaml picks it:
  claude-sonnet-5-5              Claude, through `provider` (anthropic or vertex)
  openai:<model>                 any other company, as company:model (google:, bedrock:, openrouter:, ollama:, ...)

Keys are looked for in the environment first (OPENAI_API_KEY, GOOGLE_API_KEY, AWS sign-in, ...), then where
`notesos setup` saved them. This is the only file that knows about Pydantic AI; the rest of Notes OS calls
`connect` and `ask`.
"""

from __future__ import annotations

import asyncio
import base64
import os
import time
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from .config import Config
from .util import log

# Pydantic AI's start-up banner and its daily check for updates.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")

RETRY_WAITS = (5, 20)  # seconds; Claude's own library already retries, so this is for the other companies
OLLAMA_URL = "http://localhost:11434/v1"


class NotesError(RuntimeError):
    pass


class SignInError(NotesError):
    """The key or sign-in is missing or was refused."""


@dataclass
class Reply:
    """What came back: `result`, or None and `error` saying why it can't be used."""
    result: BaseModel | None
    error: str | None = None
    cut_off: bool = False  # stopped at max_tokens
    usage: dict | None = None  # token counts, in the shape usage.record takes


def connect(cfg: Config) -> Callable:
    """Check that the model can be reached (its library, its key) and return what builds it.

    Each call builds its own: an async client belongs to one event loop, and sections are written in
    parallel threads that each run their own.
    """
    def build():
        return _claude(cfg) if cfg.is_claude else _other(cfg)

    build()
    return build


def _claude(cfg: Config):
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.providers.anthropic import AnthropicProvider

    if cfg.provider == "vertex":
        from anthropic import AsyncAnthropicVertex

        credentials, project = google_credentials(cfg)
        client = AsyncAnthropicVertex(project_id=project, region=cfg.vertex_region, credentials=credentials,
                                      max_retries=4)
    else:
        from .keys import anthropic_client

        client = anthropic_client(asynchronous=True, max_retries=4)
    return AnthropicModel(cfg.model, provider=AnthropicProvider(anthropic_client=client))


def google_credentials(cfg: Config):
    """(credentials, project) from the service-account file, or (None, project) to use the gcloud login."""
    if not cfg.vertex_credentials:
        return None, cfg.vertex_project
    from google.oauth2 import service_account

    credentials = service_account.Credentials.from_service_account_file(
        str(Path(cfg.vertex_credentials).expanduser()),
        scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    return credentials, cfg.vertex_project or credentials.project_id


def _other(cfg: Config):
    from pydantic_ai.exceptions import UserError
    from pydantic_ai.models import infer_model
    from pydantic_ai.providers import infer_provider_class

    company, _, name = cfg.model.partition(":")
    try:
        infer_provider_class(company)
    except ValueError:
        raise NotesError(f"“{company}” isn't a company NotesOS knows. `model` is company:model, for example "
                         "openai:…, google:…, bedrock:…, openrouter:… or ollama:…") from None
    except ImportError:
        raise NotesError(f"{company} needs an extra library: pip install \"pydantic-ai-slim[{company}]\"") from None
    try:
        if cfg.api_base and company in ("openai", "openai-chat"):
            from pydantic_ai.models.openai import OpenAIChatModel

            return OpenAIChatModel(name, provider=_provider(company, cfg))
        return infer_model(cfg.model, provider_factory=lambda c: _provider(c, cfg))
    except UserError as e:
        raise SignInError(f"Can't use {cfg.model}: {e}\nRun `notesos setup` to add the key.") from e


def _provider(company: str, cfg: Config):
    from pydantic_ai.exceptions import UserError
    from pydantic_ai.providers import infer_provider, infer_provider_class

    from .keys import find_key

    if company == "google-cloud":
        credentials, project = google_credentials(cfg)
        return infer_provider_class(company)(credentials=credentials, project=project, location=cfg.vertex_region)
    if company == "ollama":
        url = cfg.api_base or os.environ.get("OLLAMA_BASE_URL") or OLLAMA_URL
        return infer_provider_class(company)(base_url=url)
    if cfg.api_base and company in ("openai", "openai-chat"):
        key = os.environ.get("OPENAI_API_KEY") or find_key("openai") or "not-needed"
        return infer_provider_class(company)(base_url=cfg.api_base, api_key=key)
    try:
        return infer_provider(company)  # its own environment variable
    except UserError:
        key = find_key(company)
        if not key:
            raise
        return infer_provider_class(company)(api_key=key)


def ask(build: Callable, cfg: Config, system: str, content: list[dict], schema: type[BaseModel],
        max_tokens: int) -> Reply:
    """One call that answers in the shape of `schema`. Raises NotesError when asking again won't help."""
    from pydantic_ai import exceptions as ex

    waits = () if cfg.is_claude else RETRY_WAITS
    temporary = (ex.ModelRateLimitError, ex.ModelUnavailableError, ex.ModelServerError, ex.ModelConnectionError)
    for wait in (*waits, None):
        try:
            return asyncio.run(_ask(build, cfg, system, content, schema, max_tokens))
        except ex.ModelAuthenticationError as e:
            raise SignInError(f"{company_name(cfg)} didn't accept the API key or sign-in (authentication): "
                              f"{_message(e)}") from e
        except temporary as e:
            if wait is None:
                raise NotesError(f"{cfg.model}: {_message(e)}") from e
            log(f"{company_name(cfg)} is busy or unreachable; trying again in {wait} s")
            time.sleep(wait)
        except ex.ModelAPIError as e:
            raise NotesError(f"{cfg.model}: {_message(e)}") from e
    raise AssertionError("unreachable")


async def _ask(build, cfg: Config, system: str, content: list[dict], schema: type[BaseModel],
               max_tokens: int) -> Reply:
    from pydantic_ai import Agent, NativeOutput, capture_run_messages
    from pydantic_ai.exceptions import ModelAPIError, UnexpectedModelBehavior
    from pydantic_ai.messages import ModelResponse

    model = build()
    if any(b["type"] == "image" for b in content) and model.profile.get("supports_image_input") is False:
        raise NotesError(f"{cfg.model} can't read images, so it can't use the screenshots. Choose another model, "
                         "or set `screenshots: off` for notes from the words alone.")
    native = cfg.is_claude or model.profile.get("supports_json_schema_output")
    agent = Agent(model, output_type=NativeOutput(schema) if native else schema, instructions=system, retries=0,
                  model_settings=_settings(cfg, model, max_tokens))
    result, error = None, None
    with capture_run_messages() as messages, warnings.catch_warnings():
        warnings.simplefilter("ignore")  # settings a model doesn't have are left out, which is fine here
        async with agent:
            try:
                result = (await agent.run([_part(b) for b in content])).output
            except ModelAPIError:
                raise
            except UnexpectedModelBehavior as e:
                error = str(e.__cause__ or e)
    reply = next((m for m in reversed(messages) if isinstance(m, ModelResponse)), None)
    if reply is None:
        return Reply(result, error)
    if reply.finish_reason == "content_filter":
        raise NotesError(f"{company_name(cfg)} declined this section (refusal). Try a different model in config.")
    cut_off = reply.finish_reason == "length"
    return Reply(None if cut_off else result, "the reply was cut off at max_tokens" if cut_off else error,
                 cut_off, _tokens(reply.usage))


def _settings(cfg: Config, model, max_tokens: int) -> dict:
    if not cfg.is_claude:
        thinks = model.profile.get("supports_thinking")
        return {"max_tokens": max_tokens, **({"thinking": cfg.effort} if thinks else {})}
    settings = {"max_tokens": max_tokens, "anthropic_effort": cfg.effort}
    if cfg.provider == "anthropic":
        # If a safety classifier declines, the API retries on a fallback model in the same call.
        # (Not available on Vertex AI.)
        settings["anthropic_betas"] = ["server-side-fallback-2026-07-01"]
        settings["extra_body"] = {"fallbacks": "default"}
    return settings


def _part(block: dict):
    from pydantic_ai import BinaryContent

    if block["type"] == "text":
        return block["text"]
    source = block["source"]
    return BinaryContent(data=base64.b64decode(source["data"]), media_type=source["media_type"])


def _tokens(u) -> dict:
    """Pydantic AI counts cached tokens inside input_tokens; usage.record wants them apart."""
    read, write = u.cache_read_tokens or 0, u.cache_write_tokens or 0
    return {"input_tokens": max(0, (u.input_tokens or 0) - read - write), "output_tokens": u.output_tokens or 0,
            "cache_read_input_tokens": read, "cache_creation_input_tokens": write}


def _message(e: Exception) -> str:
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        inner = body.get("error", body)
        if isinstance(inner, dict) and inner.get("message"):
            return str(inner["message"])
    return getattr(e, "message", None) or str(e)


class _Hello(BaseModel):
    reply: str


def ping(cfg: Config) -> None:
    """One tiny message, to check the key and the model. Raises NotesError if it doesn't work."""
    reply = ask(connect(cfg), cfg, "Reply with the word OK.", [{"type": "text", "text": "Hello"}], _Hello, 2000)
    if reply.result is None:
        raise NotesError(f"{cfg.model} answered, but not in the format NotesOS needs: {reply.error}")


NAMES = {"anthropic": "Claude", "vertex": "Claude", "openai": "OpenAI", "openai-chat": "OpenAI", "google": "Gemini",
         "google-cloud": "Google Cloud", "bedrock": "Amazon Bedrock", "openrouter": "OpenRouter", "ollama": "Ollama"}


def company_name(cfg: Config) -> str:
    return NAMES.get(cfg.company, cfg.company)
