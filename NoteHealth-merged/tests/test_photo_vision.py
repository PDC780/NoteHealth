import io
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

import photo_vision


class KeyboardAssessmentTests(unittest.TestCase):
    def setUp(self):
        image = Image.new("RGB", (240, 240), "white")
        ImageDraw.Draw(image).rectangle((30, 30, 210, 210), fill="gray")
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        self.photos = [buffer.getvalue()] * 6
        self.views = ["lid", "bottom", "screen", "keyboard", "ports", "ports"]

    def assess(self, keyboard, confirmation=None):
        overview = {"grade": "no_clear_wear", "defects": []}
        responses = [overview, keyboard]
        if confirmation is not None:
            responses.append(confirmation)
        with patch.object(photo_vision, "ask_model", side_effect=responses) as model:
            result = photo_vision.assess(self.photos, self.views)
            image_counts = [
                sum(part["type"] == "image_url" for part in call.args[1])
                for call in model.call_args_list
            ]
        self.assertEqual(image_counts, [1, 3] if confirmation is None else [1, 3, 1])
        self.assertIn("Повторных снимков пропущено: 5", result["warnings"][0])
        return result

    def test_missing_backspace_caps_grade_and_keeps_photo_number(self):
        missing = {"status": "missing", "key": "Backspace", "evidence": "exposed_switch"}
        result = self.assess(missing, missing.copy())
        self.assertEqual(result["score"], 3)
        self.assertEqual(result["visible_defects"], [
            {"kind": "Отсутствует клавиша Backspace", "part": "клавиатура", "photo": 1}
        ])

    def test_missing_key_without_evidence_requires_a_closer_photo(self):
        result = self.assess({"status": "missing", "key": "Backspace", "evidence": "none"})
        self.assertIsNone(result["score"])
        self.assertEqual(result["visible_defects"], [])
        self.assertTrue(any("крупным планом" in warning for warning in result["warnings"]))

    def test_one_repeated_view_does_not_get_a_perfect_overall_grade(self):
        result = self.assess({"status": "no_missing_key", "key": "unknown", "evidence": "none"})
        self.assertIsNone(result["score"])
        self.assertEqual(result["visible_defects"], [])

    def test_crop_only_detection_is_not_reported(self):
        result = self.assess(
            {"status": "missing", "key": "Enter", "evidence": "empty_socket"},
            {"status": "no_missing_key", "key": "unknown", "evidence": "none"},
        )
        self.assertIsNone(result["score"])
        self.assertEqual(result["visible_defects"], [])

    def test_conflicting_key_names_are_not_reported(self):
        result = self.assess(
            {"status": "missing", "key": "Enter", "evidence": "empty_socket"},
            {"status": "missing", "key": "Backspace", "evidence": "empty_socket"},
        )
        self.assertIsNone(result["score"])
        self.assertEqual(result["visible_defects"], [])
