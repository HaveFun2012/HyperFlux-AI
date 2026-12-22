"""HTTP client for the local KoboldCpp text-generation API."""

import json
import re
import secrets
import time

import requests

from hyperflux.config import Config

_SERVER = Config.KOBOLD_API_URL.rsplit("/api/v1/generate", 1)[0]
STREAM_URL = _SERVER + "/api/extra/generate/stream"
MAX_CONTEXT_URL = _SERVER + "/api/extra/true_max_context_length"
TOKEN_COUNT_URL = _SERVER + "/api/extra/tokencount"


def stream_generate(payload, on_token):
    """Stream a generation, calling on_token(new_token) as tokens arrive.

    Returns (text, finish_reason). text is None if streaming is unsupported or
    produced nothing. finish_reason is "stop", "length" (hit max_length), "error",
    or None if the server didn't say.
    """
    tokens = []
    finish_reason = None
    # A key of its own: KoboldCpp's stream can otherwise hand back the previous
    # request's reply (seen after a short non-streamed request).
    payload = {"genkey": "HFX" + secrets.token_hex(6), **payload}
    with requests.post(
        STREAM_URL,
        json=payload,
        headers={"Accept": "text/event-stream"},
        # The first token can take minutes on a slow GPU (a long prompt with web sources
        # is read in full first); same limit as non-streamed generation.
        timeout=(10, 600),
        stream=True,
    ) as response:
        if response.status_code in {404, 405, 501}:
            return None, None
        response.raise_for_status()
        response.encoding = "utf-8"
        for line in response.iter_lines(chunk_size=1, decode_unicode=True):
            if not isinstance(line, str) or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                event = json.loads(data)
            except json.JSONDecodeError as error:
                raise ValueError("KoboldCPP returned malformed streaming data.") from error
            if not isinstance(event, dict):
                raise ValueError("KoboldCPP returned an invalid streaming event.")
            token = event.get("token")
            if isinstance(token, str) and token:
                tokens.append(token)
                on_token(token)
            if event.get("finish_reason"):
                finish_reason = event["finish_reason"]
    return ("".join(tokens) if tokens else None), finish_reason


def generate(payload):
    """Non-streaming generation; returns (text, finish_reason)."""
    # Long replies on a slow PC can take minutes, so allow up to 10.
    response = requests.post(Config.KOBOLD_API_URL, json=payload, timeout=(10, 600))
    response.raise_for_status()
    json_data = response.json()
    if "results" in json_data and isinstance(json_data["results"], list) and json_data["results"]:
        first = json_data["results"][0]
        return first.get("text", ""), first.get("finish_reason")
    return json_data.get("text", str(json_data)), None


def fetch_max_context():
    """KoboldCpp's context size (from --contextsize), or None if unknown."""
    try:
        response = requests.get(MAX_CONTEXT_URL, timeout=5)
        response.raise_for_status()
        value = response.json().get("value")
    except (requests.exceptions.RequestException, ValueError, AttributeError):
        return None
    return value if isinstance(value, int) and value > 0 else None


_count_failed_at = None  # when counting last failed: a server that is off takes ~2 s to say so
RETRY_COUNT_AFTER = 10.0


def count_tokens(text):
    """How many tokens the loaded model makes of text, or None if the server can't say (then it
    isn't asked again for a few seconds, so reading a file doesn't wait on a server that is off)."""
    global _count_failed_at
    if _count_failed_at is not None and time.monotonic() - _count_failed_at < RETRY_COUNT_AFTER:
        return None
    try:
        response = requests.post(TOKEN_COUNT_URL, json={"prompt": text}, timeout=10)
        response.raise_for_status()
        value = response.json().get("value")
    except (requests.exceptions.RequestException, ValueError, AttributeError):
        _count_failed_at = time.monotonic()
        return None
    _count_failed_at = None
    return value if isinstance(value, int) and value >= 0 else None


def fetch_model_name():
    """Return the loaded model's file name, or None if KoboldCpp doesn't report a real one."""
    try:
        response = requests.get(Config.KOBOLD_MODEL_URL, timeout=5)
        response.raise_for_status()
        model_info = response.json()
    except (requests.exceptions.RequestException, ValueError):
        return None
    model_name = model_info.get("result") if isinstance(model_info, dict) else None
    if not isinstance(model_name, str) or not model_name.strip():
        return None
    model_name = model_name.strip()
    if model_name.casefold().strip("/") in {"model", "koboldcpp/model"}:
        return None
    return model_name.replace("\\", "/").rsplit("/", 1)[-1]


def clean_response(text):
    """Strip turn markers and speaker labels the model sometimes echoes."""
    text = text.replace("<end_of_turn>", "").replace("<turn|>", "").strip()
    text = _TRAILING_END.sub("", text)
    return re.sub(
        r'^(?:Copilot|Assistant|HyperFlux|Qwen|GLM|Gemma|Llama|Mistral|DeepSeek|Granite):\s*',
        '',
        text,
        flags=re.IGNORECASE,
    )


# Gemma 4 native thoughts first, then older tag styles some models emit.
_THOUGHT_BLOCKS = (
    re.compile(r"<\|channel>(?:thought)?\s*([\s\S]*?)(<channel\|>|$)"),
    re.compile(r"<think(?:ing)?\b[^>]*>([\s\S]*?)(</think(?:ing)?>|$)", re.IGNORECASE),
    re.compile(r"<reasoning\b[^>]*>([\s\S]*?)(</reasoning\s*>|$)", re.IGNORECASE),
)
# HyperFlux prompts Gemma 4, but the model picker can load any GGUF, so clean up the
# tags other models use: <answer>...</answer> around the reply (DeepSeek R1 style), and
# chat tokens that leak into the text (ChatML, Llama, GLM).
_STRAY_MARKERS = re.compile(
    r"<\|channel>|<channel\|>|<\|turn>|<\|start_of_role\|>|<\|end_of_role\|>|<\|end_of_text\|>|</?think(?:ing)?\b[^>]*>|</?reasoning\b[^>]*>|"
    r"</?answer\s*>|<\|im_(?:start|end)\|>|<\|(?:user|assistant|system|observation)\|>|"
    r"<\|start_header_id\|>|<\|end_header_id\|>|<\|begin_of_text\|>|\[gMASK\]|<sop>",
    re.IGNORECASE,
)
# End-of-reply tokens, removed only at the end so a code example keeping "</s>" is safe.
_TRAILING_END = re.compile(
    r"(?:\s*(?:</s>|<\|endoftext\|>|<\|eot_id\|>|<\|im_end\|>|<end_of_turn>|</turn>|</?turn\|>|<\|end_of_text\|>|<\|end\|>))+\s*$",
    re.IGNORECASE,
)


# A tool call (still being written, too) and results are never part of the answer.
_TOOL_MARKUP = re.compile(r"<\|tool_call>[\s\S]*?(?:<tool_call\|>|$)|<\|tool_response>[\s\S]*?(?:<tool_response\|>|$)|"
                          r"<tool_call>[\s\S]*?(?:</tool_call>|$)")


def split_thinking(text):
    """Split model output into (thinking, answer, thinking_done).

    thinking_done is False while a thought block is still open (mid-stream).
    """
    thoughts = []
    thinking_done = True
    for pattern in _THOUGHT_BLOCKS:
        while True:
            match = pattern.search(text)
            if not match:
                break
            thoughts.append(match.group(1).strip())
            if not match.group(2):
                thinking_done = False
            text = text[:match.start()] + text[match.end():]
    text = _TOOL_MARKUP.sub("", text)
    answer = _TRAILING_END.sub("", text)
    answer = _trim_partial_marker(_STRAY_MARKERS.sub("", answer).rstrip()).strip()
    return "\n\n".join(t for t in thoughts if t), answer, thinking_done


# Mid-stream (or after Ctrl+C) the text can end with half a marker, like "<|chan".
_STREAM_MARKERS = ("<|channel>", "<channel|>", "<|turn>", "<turn|>", "<think>", "</think>",
                   "<reasoning>", "</reasoning>", "<|tool_call>", "<|tool_response>", "<tool_call>")


def _trim_partial_marker(text):
    for marker in _STREAM_MARKERS:
        for size in range(len(marker) - 1, 1, -1):
            if text.endswith(marker[:size]):
                return text[:-size]
    return text


def split_reasoning_summary(text, allow_reasoning=True):
    """Return (thinking, answer); thinking is dropped when allow_reasoning is False."""
    thinking, answer, _ = split_thinking(text)
    return (thinking if allow_reasoning else ""), answer
