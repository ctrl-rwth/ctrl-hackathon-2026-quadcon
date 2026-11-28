"""Claude as the vision-language model behind label_reader.

label_reader only needs a function `ask(prompt, image_paths) -> str`. This module
builds one on the Anthropic SDK. Keeping the API call here means label_reader and
its tests stay free of network code, and swapping the provider is one import.

Needs ANTHROPIC_API_KEY in the environment (or an `ant auth login` profile).
"""
from __future__ import annotations

import base64
import mimetypes
from pathlib import Path

import anthropic

from .label_reader import AskFn

DEFAULT_MODEL = "claude-opus-5-5"


def _image_block(path: str) -> dict:
    media_type = mimetypes.guess_type(path)[0] or "image/jpeg"
    data = base64.standard_b64encode(Path(path).read_bytes()).decode("ascii")
    return {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}


def make_ask(model: str = DEFAULT_MODEL, effort: str = "medium", max_tokens: int = 2000,
             client: anthropic.Anthropic | None = None) -> AskFn:
    """Return an `ask(prompt, image_paths)` closure that calls Claude.

    Images go first, the prompt last: the model then reads the question with the
    pictures already in view. A refusal (stop_reason == "refusal") returns an
    empty string, which label_reader parses as "unreadable" -> PLEASE_CHECK.
    """
    client = client or anthropic.Anthropic()

    def ask(prompt: str, image_paths: list[str]) -> str:
        content = [_image_block(p) for p in image_paths] + [{"type": "text", "text": prompt}]
        resp = client.beta.messages.create(
            model=model,
            max_tokens=max_tokens,
            output_config={"effort": effort},
            # If a safety classifier declines, the API re-runs on a fallback model
            # inside the same call instead of returning nothing.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": content}],
        )
        if resp.stop_reason == "refusal":
            return ""
        return "".join(b.text for b in resp.content if b.type == "text")

    return ask
