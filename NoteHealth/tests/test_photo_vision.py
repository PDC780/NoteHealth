import io
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

import photo_vision


class KeyboardAssessmentTests(unittest.TestCase):
    def setUp(self):
        guard = patch.object(photo_vision, "check_view", return_value=photo_vision.VIEWS)
        guard.start()
        self.addCleanup(guard.stop)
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

class VerifiedKeyboardTests(unittest.TestCase):
    def setUp(self):
        guard = patch.object(photo_vision, "check_view", return_value=photo_vision.VIEWS)
        guard.start()
        self.addCleanup(guard.stop)
        image = Image.new("RGB", (240, 240), "white")
        ImageDraw.Draw(image).rectangle((30, 30, 210, 210), fill="gray")
        buf = io.BytesIO()
        image.save(buf, "PNG")
        self.photo = buf.getvalue()
        self.missing = {"kind": "missing_key", "part": "keyboard", "photo": 1}
        self.crack = {"kind": "crack", "part": "screen", "photo": 1}

    def run_check(self, overview, status, views=("keyboard",)):
        with patch.dict("os.environ", {"NOTEHEALTH_KEY_VERIFIER": "test"}),                 patch.object(photo_vision, "ask_model", return_value=overview),                 patch.object(photo_vision, "inspect_verified_keyboard",
                             side_effect=status if isinstance(status, Exception) else None,
                             return_value={"status": status, "key": "unknown"}) as check:
            result = photo_vision.assess([self.photo]*len(views), views)
            self.assertEqual(check.call_count, int("keyboard" in views))
            return result

    def test_overview_cannot_bypass_negative_or_failed_check(self):
        for status in ("no_missing_key", "unclear", OSError("weights unavailable")):
            with self.subTest(status=status):
                result = self.run_check({"grade": "visible_wear", "defects": [self.missing]}, status)
                self.assertEqual(result["visible_defects"], [])
                self.assertIsNone(result["score"])
                self.assertTrue(result["warnings"])

    def test_without_keyboard_view_requests_keyboard_photo(self):
        result = self.run_check({"grade": "visible_wear", "defects": [self.missing]},
                                "unclear", ("lid",))
        self.assertEqual(result["visible_defects"], [])
        self.assertIsNone(result["score"])

    def test_rejecting_extra_key_preserves_real_crack(self):
        result = self.run_check({"grade": "obvious_major_damage",
                                 "defects": [self.crack, self.missing]}, "no_missing_key")
        self.assertEqual(result["score"], 1)
        self.assertEqual(result["visible_defects"], [{"kind": "Трещина", "part": "экран", "photo": 1}])

    def test_two_confirmed_defects_are_preserved(self):
        result = self.run_check({"grade": "obvious_major_damage",
                                 "defects": [self.crack, self.missing]}, "missing")
        self.assertEqual(result["score"], 1)
        self.assertEqual(len(result["visible_defects"]), 2)

    def test_six_duplicates_one_report(self):
        result = self.run_check({"grade": "no_clear_wear", "defects": []}, "missing",
                                ("lid", "bottom", "screen", "keyboard", "ports", "ports"))
        self.assertEqual(result["score"], 3)
        self.assertEqual(result["visible_defects"], [
            {"kind": "Отсутствует клавиша", "part": "клавиатура", "photo": 1}])
        self.assertIn("Key v7", result["model"])

    def test_crop_must_be_confirmed(self):
        import types
        module = types.SimpleNamespace(candidate=lambda image, directory: (image, .999))
        with patch.dict("sys.modules", {"key_verifier": module}):
            for answer in ("intact", "unclear", "exposed_switch"):
                with patch.object(photo_vision, "ask_model", return_value={"center": answer}):
                    result = photo_vision.inspect_verified_keyboard(self.photo, "test")
                    self.assertEqual(result["status"] == "missing", answer == "exposed_switch")
