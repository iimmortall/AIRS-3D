"""Translate a scene brief and geometry feedback into a validated Blender plan."""

import base64
import json
import mimetypes
import os
from pathlib import Path

from agent_utils.model_config import DEFAULT_SCENE_MODEL, OPENAI_BASE_URL, chat_sampling_options
from agent_utils.scene_plan import validate_plan


PLAN_INSTRUCTIONS = """Plan an editable indoor room for robotics. Return a JSON object with:
- size: [width, depth, height] in metres. The floor spans [-width/2, width/2] and [-depth/2, depth/2], at z=0.
- spawn: robot [x, y], inside the south doorway with a clear approach.
- optional window_x: the centre of a window on the north wall.
- optional partitions: [x, doorway_y] pairs, each representing a wall running north to south with one doorway.
- assets: a list of objects. Each object has id (unique lowercase letters, numbers and underscores),
  category (its specific name for inventory checks), shape, size [width, depth, height],
  position [x, y, bottom_z], and optional yaw in degrees (front is local -Y).
  Supported shapes: box, cylinder, sphere, table, shelf, chair, sofa, bed, bunk_bed, loft_bed,
  cabinet, screen, appliance, lamp, microscope, plant, laptop, tub, toilet, easel, piano.
  Use mount (ground, object, wall, ceiling), parent (an earlier supporting asset ID), and
  levels (shelf heights from the asset base) to describe physical support.
  Set sides to functional approach sides (front, back, left, right), or [] for decoration.
  Include action (press, turn, slide, hinge) for equipment with a control the robot can approach.
  Use color (wood, light, dark, blue, green, accent, neutral, teal) and supplemental (boolean).

Match the brief and any reference image first, including exact quantities of requested objects.
Aim for 50 distinct assets by placing useful loose objects on actual worktops and shelf levels.
Keep the entrance, circulation routes and equipment approaches clear. Place objects in activity
zones and avoid unsupported footprints, overlapping objects and inaccessible controls.
When revising, fix the named violations while preserving required categories and controls.
Output the JSON plan only."""


class RoomPlanner:
    """OpenAI-compatible chat/vision planner with an optional top-down image."""

    def __init__(self, model=None, base_url=None, api_key=None, image: Path | None = None):
        self.model = model or os.getenv("SCENEGEN_MODEL") or DEFAULT_SCENE_MODEL
        self.base_url = (base_url or os.getenv("SCENEGEN_BASE_URL") or OPENAI_BASE_URL).rstrip("/")
        self.api_key = api_key or os.getenv("SCENEGEN_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not self.api_key:
            raise ValueError("Set SCENEGEN_API_KEY or OPENAI_API_KEY to use the room planner.")
        self.image_url = None
        if image:
            mime_type = mimetypes.guess_type(image.name)[0]
            if mime_type not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
                raise ValueError("The reference image must be PNG, JPEG, WebP or GIF.")
            encoded = base64.b64encode(image.read_bytes()).decode("ascii")
            self.image_url = f"data:{mime_type};base64,{encoded}"

    def __call__(self, description, feedback=None):
        import requests

        message = description
        if feedback:
            message = json.dumps({"scene_brief": description, "evaluation_feedback": feedback}, ensure_ascii=False)
        if self.image_url:
            message = [
                {"type": "text", "text": message},
                {"type": "image_url", "image_url": {"url": self.image_url}},
            ]
        response = requests.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                **chat_sampling_options(self.model, .2),
                "max_completion_tokens": 18000,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": PLAN_INSTRUCTIONS},
                    {"role": "user", "content": message},
                ],
            },
            timeout=600,
        )
        response.raise_for_status()
        try:
            content = response.json()["choices"][0]["message"]["content"]
            return validate_plan(json.loads(content))
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("The planning API did not return a valid room plan.") from error
