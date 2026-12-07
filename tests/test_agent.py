import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from agent_utils.scene_plan import TARGETS
from airs3d.agent import AgentConfig, run_agent
from airs3d.planner import RoomPlanner


def cabinet_plan(action):
    return {"size": [5, 4, 2.5], "assets": [
        {"id": "cabinet", "category": "cabinet", "shape": "cabinet", "action": action,
         "size": [1, .5, 1], "position": [1, 1, 0]},
    ]}


def score(collision=False):
    return {
        "scores": {"ACC": 1, "NAV": 1, "COL": float(collision), "SUP": 1, "OOB": 0, "ASSETS": 50},
        "targets": {key: key != "COL" or not collision for key in TARGETS},
        "robot": {"NAV": 1, "ACC_OP": 1, "actions": {"cabinet": {"passed": True}}},
        "details": {"COL": {"collision_results": {
            "cabinet": {"in_collision": collision, "colliding_with": ["desk"] if collision else []},
        }}},
        "errors": {},
    }


class AgentTests(unittest.TestCase):
    def test_repair_receives_failure_details_and_preserves_the_action(self):
        planner = Mock(model="test-model", side_effect=[
            cabinet_plan("hinge"), cabinet_plan("slide"), cabinet_plan("hinge"),
        ])
        with tempfile.TemporaryDirectory() as temp, patch(
            "airs3d.agent.score_attempt", side_effect=[score(collision=True), score(), score()],
        ):
            output = Path(temp)
            result = run_agent("Cabinet with a hinged door", output, AgentConfig(output), planner=planner)
            self.assertEqual(result["selected_attempt"], 3)
            self.assertEqual(json.loads((output / "result.json").read_text()), result)

        first_feedback = planner.call_args_list[1].args[1]
        self.assertEqual(first_feedback["collisions"], {"cabinet": ["desk"]})
        self.assertFalse(first_feedback["targets_met"]["COL"])
        second_feedback = planner.call_args_list[2].args[1]
        self.assertEqual(second_feedback["inventory_regression"]["operations"], [
            {"category": "cabinet", "action": "hinge", "missing": 1},
        ])

    @patch("requests.post")
    def test_image_and_repair_feedback_are_both_sent_to_the_planner(self, post):
        with tempfile.TemporaryDirectory() as temp:
            image = Path(temp) / "room.png"
            image.write_bytes(b"test image bytes")
            planner = RoomPlanner(model="gpt-6.2-sol", base_url="https://example.invalid/v1",
                                  api_key="test-key", image=image)
            post.return_value.json.return_value = {
                "choices": [{"message": {"content": json.dumps(cabinet_plan("hinge"))}}],
            }

            self.assertEqual(planner("Cabinet", {"collisions": {"cabinet": ["desk"]}}), cabinet_plan("hinge"))

        request = post.call_args.kwargs["json"]
        content = request["messages"][1]["content"]
        self.assertIn('"collisions"', content[0]["text"])
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertEqual(request["reasoning_effort"], "medium")
