# llm.py
#
# One way to ask a language model, whichever provider: Claude through the Anthropic SDK
# or GPT through the OpenAI SDK. LLM_PROVIDER picks the default, and a request can name
# the other one, so both can answer the same question side by side.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] Anthropic Python SDK: https://github.com/anthropics/anthropic-sdk-python
# [1] OpenAI Python SDK, Responses API: https://github.com/openai/openai-python
# [2] Claude refusals and server-side fallbacks: https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback

import logging
import os

import anthropic
import openai

from .logs import log_event

PROVIDERS = ("claude", "openai")
CLAUDE_MODEL = "claude-opus-5-5"
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-5.5")
OPENAI_JUDGE_MODEL = os.environ.get("OPENAI_JUDGE_MODEL") or OPENAI_MODEL   # checks answers; may be stronger
MAX_TOKENS = 16000                       # thinking and answer together
KEYS = {"claude": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}

log = logging.getLogger("llm")

# Resources: one client per provider, made on first use, so a missing key only stops that provider
clients = {}


def ready_providers():
    """
    Helper method for the providers whose key is set, so the UI offers only those.

    :return: List of "claude" and/or "openai"
    """
    return [p for p in PROVIDERS if os.environ.get(KEYS[p])]


def default_provider():
    """
    Helper method for reading the provider used when a request names none.

    :return: "claude" or "openai"
    """
    provider = os.environ.get("LLM_PROVIDER", "openai").lower()
    return provider if provider in PROVIDERS else "openai"


def get_client(provider):
    """
    Helper method for making the provider's client once its key is set.

    :param provider: "claude" or "openai"
    :return: Either error message in case of failure or the async client in case of success.
    """
    if provider not in PROVIDERS:
        return f"provider must be one of {', '.join(PROVIDERS)}", None
    if not os.environ.get(KEYS[provider]):
        return f"{KEYS[provider]} is not set", None
    if provider not in clients:
        # [0] [1] both read their key from the environment
        clients[provider] = anthropic.AsyncAnthropic() if provider == "claude" else openai.AsyncOpenAI()
    return None, clients[provider]


async def ask(provider, system, turns, effort, judge=False):
    """
    Helper method for one model call.

    :param provider: "claude" or "openai"
    :param system: The instructions
    :param turns: List of (role, text), role "user" or "assistant", ending with the user's
    :param effort: "low" for quick choices, "medium" for answers
    :param judge: True when checking an answer: OpenAI then uses OPENAI_JUDGE_MODEL
    :return: Either error message in case of failure or the reply text in case of success.
    """
    error, client = get_client(provider)
    if error:
        return error, None
    messages = [{"role": role, "content": text} for role, text in turns]
    if provider == "claude":
        return await ask_claude(client, system, messages, effort)
    return await ask_openai(client, OPENAI_JUDGE_MODEL if judge else OPENAI_MODEL, system, messages, effort)


async def ask_claude(client, system, messages, effort):
    """
    Helper method for asking Claude. Thinking is always on for this model; effort sets how much.
    If Claude declines, the API itself retries on a fallback model [2].

    :return: Either error message in case of failure or the reply text in case of success.
    """
    try:
        response = await client.beta.messages.create(
            model=CLAUDE_MODEL, max_tokens=MAX_TOKENS, system=system, messages=messages,
            output_config={"effort": effort},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    except anthropic.AuthenticationError:
        return "the Anthropic key was rejected", None
    except anthropic.RateLimitError:
        return "Claude is rate limited, try again in a minute", None
    except anthropic.APIStatusError as e:
        return f"Claude error {e.status_code}: {e.message}", None
    except anthropic.APIConnectionError:
        return "could not reach the Anthropic API", None

    if response.stop_reason == "refusal":
        return "the model declined to answer this", None
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    log_event(log, "llm_answered", provider="claude", model=response.model,
              input_tokens=response.usage.input_tokens, output_tokens=response.usage.output_tokens)
    return (None, text) if text else ("the model gave an empty answer", None)


async def ask_openai(client, model, system, messages, effort):
    """
    Helper method for asking GPT through the Responses API. GPT-5 models reason first;
    effort sets how much, as for Claude.

    :return: Either error message in case of failure or the reply text in case of success.
    """
    reasoning = {"reasoning": {"effort": effort}} if model.startswith(("gpt-5", "o")) else {}
    try:
        # store=False: OpenAI keeps no retrievable copy of the excerpts and answer (it would by default)
        response = await client.responses.create(model=model, instructions=system, input=messages,
                                                 max_output_tokens=MAX_TOKENS, store=False, **reasoning)
    except openai.AuthenticationError:
        return "the OpenAI key was rejected", None
    except openai.RateLimitError:
        return "OpenAI is rate limited, try again in a minute", None
    except openai.APIStatusError as e:
        return f"OpenAI error {e.status_code}: {e.message}", None
    except openai.APIConnectionError:
        return "could not reach the OpenAI API", None

    text = (response.output_text or "").strip()
    log_event(log, "llm_answered", provider="openai", model=response.model,
              input_tokens=response.usage.input_tokens, output_tokens=response.usage.output_tokens)
    return (None, text) if text else ("the model gave an empty answer", None)

### EOF
