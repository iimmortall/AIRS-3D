"""Image endpoints used by the texture stages."""

import base64
import io
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests
from PIL import Image

from model_config import OPENAI_BASE_URL


def generate_texture(model, prompt, *, api_key=None, base_url=None, ratio="1:1", size="1K", timeout=300):
    """Return an image from OpenAI Images or Google Interactions."""
    if model.startswith("gpt-image"):
        key = api_key or os.getenv("OPENAI_API_KEY")
        if not key:
            raise ValueError("Set OPENAI_API_KEY or SCENEGEN_TEXTURE_API_KEY for GPT Image")
        root = (base_url or OPENAI_BASE_URL).rstrip("/")
        dimensions = {"1:1": "1024x1024", "16:9": "1536x1024", "9:16": "1024x1536"}
        response = requests.post(
            f"{root}/images/generations",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": model, "prompt": prompt, "size": dimensions.get(ratio, "auto"),
                  "quality": "medium", "output_format": "png"},
            timeout=timeout,
        )
        response.raise_for_status()
        return base64.b64decode(response.json()["data"][0]["b64_json"], validate=True)

    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        raise ValueError("Set GEMINI_API_KEY or SCENEGEN_TEXTURE_API_KEY for Nano Banana")
    root = (base_url or "https://generativelanguage.googleapis.com").rstrip("/")
    if not root.endswith("/v1beta"):
        root += "/v1beta"
    response = requests.post(
        f"{root}/interactions",
        headers={"x-goog-api-key": key, "Api-Revision": "2026-05-20"},
        json={"model": model, "input": [{"type": "text", "text": prompt}],
              "response_format": {"type": "image", "aspect_ratio": ratio, "image_size": size}},
        timeout=timeout,
    )
    response.raise_for_status()
    for step in response.json().get("steps", []):
        if step.get("type") == "model_output":
            for part in step.get("content", []):
                if part.get("type") == "image" and part.get("data"):
                    return base64.b64decode(part["data"], validate=True)
    raise ValueError("Google Interactions returned no final image")


def save_texture(path, image_bytes):
    """Decode and atomically publish a PNG that Blender can read."""
    path = Path(path)
    with Image.open(io.BytesIO(image_bytes)) as image:
        with NamedTemporaryFile(dir=path.parent, prefix=".texture-", delete=False) as stream:
            temporary = Path(stream.name)
        try:
            image.convert("RGB").save(temporary, format="PNG")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
