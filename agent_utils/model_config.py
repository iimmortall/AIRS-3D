"""Shared defaults and sampling parameters for the scene-generation models."""

DEFAULT_SCENE_MODEL = "gpt-6.2-sol"
DEFAULT_TEXTURE_MODEL = "gemini-nano-banana-2.1"
DEFAULT_GPT_IMAGE_MODEL = "gpt-image-2.6-sunburst"
OPENAI_BASE_URL = "https://api.openai.com/v1"


def chat_sampling_options(model, temperature):
    if (model or "").lower().startswith("gpt-6"):
        return {"reasoning_effort": "medium"}
    return {"temperature": temperature}
