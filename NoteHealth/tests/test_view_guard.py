"""Regression tests for the photo input guard. No external weights required."""
from io import BytesIO
from unittest.mock import patch

from PIL import Image, ImageDraw
import pytest

import photo_vision as vision
import view_guard


def photo(color="black"):
    image = Image.new("RGB", (240, 240), "white")
    ImageDraw.Draw(image).ellipse((20, 20, 200, 190), fill=color)
    buffer = BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def scores(**values):
    return dict.fromkeys(["lid", "bottom", "keyboard", "screen", "open", "ports",
                          "detail", "unrelated"], 20.0) | values


@pytest.mark.parametrize("angle", sorted(vision.VIEWS))
def test_unrelated_never_reaches_grader(angle):
    with patch.object(view_guard, "similarities", return_value=scores(unrelated=32)), patch.object(
            vision, "ask_model") as grader:
        result = vision.assess([photo()], [angle])
    grader.assert_not_called()
    assert result["input_rejected"] and result["score"] is None
    assert not result["visible_defects"]


@pytest.mark.parametrize("values", [dict(open=31), dict(bottom=32), dict(keyboard=30),
                                    dict(lid=28, unrelated=27.8), dict(lid=float("nan"))])
def test_wrong_or_ambiguous_lid(values):
    with patch.object(view_guard, "similarities", return_value=scores(**values)), patch.object(
            vision, "ask_model") as grader:
        result = vision.assess([photo()], ["lid"])
    grader.assert_not_called()
    assert result["score"] is None and "№1" in result["warnings"][0]


@pytest.mark.parametrize("subject", ["phone", "laptop screenshot", "a flower", None])
def test_subject_must_agree(subject):
    with patch.object(view_guard, "similarities", return_value=scores(lid=31)), patch.object(
            vision, "ask_model", return_value={"subject": subject}) as model:
        result = vision.assess([photo()], ["lid"])
    assert model.call_count == 1
    assert result["score"] is None and result["input_rejected"]


def test_mixed_upload_points_to_the_invalid_image():
    with patch.object(view_guard, "similarities", side_effect=[scores(lid=30), scores(unrelated=33)]), patch.object(
            vision, "ask_model", return_value={"subject": "laptop"}) as model:
        result = vision.assess([photo(), photo("blue")], ["lid", "screen"])
    assert model.call_count == 1
    assert result["score"] is None and "№2" in result["warnings"][0]


def test_real_lid_can_still_be_scored():
    responses = [{"subject": "closed laptop"}, {"grade": "no_clear_wear", "defects": []}]
    with patch.object(view_guard, "similarities", return_value=scores(lid=30)), patch.object(
            vision, "ask_model", side_effect=responses):
        assert vision.assess([photo()], ["lid"])["score"] == 5


@pytest.mark.parametrize("evidence, expected", [("fracture_line", 3), ("abrasion", None), ("none", None)])
def test_lid_crack_needs_matching_evidence(evidence, expected):
    claim = {"kind": "crack", "part": "lid", "photo": 1}
    answers = [{"subject": "laptop"}, {"grade": "visible_wear", "defects": [claim]}, {"evidence": evidence}]
    with patch.object(view_guard, "similarities", return_value=scores(lid=30)), patch.object(
            vision, "ask_model", side_effect=answers):
        result = vision.assess([photo()], ["lid"])
    assert result["score"] == expected
    assert bool(result["visible_defects"]) == bool(expected)


def test_missing_weights_cannot_fall_back_to_perfect_grade():
    with patch.object(view_guard, "similarities", side_effect=OSError()), patch.object(
            vision, "ask_model") as model, pytest.raises(RuntimeError, match="проверку ракурса"):
        vision.assess([photo()], ["lid"])
    model.assert_not_called()


def test_no_perfect_grade_on_conflicting_defects():
    claim = {"kind": "scratch", "part": "lid", "photo": 1}
    answers = [{"subject": "laptop"}, {"grade": "no_clear_wear", "defects": [claim]}, {"evidence": "none"}]
    with patch.object(view_guard, "similarities", return_value=scores(lid=30)), patch.object(
            vision, "ask_model", side_effect=answers):
        result = vision.assess([photo()], ["lid"])
    assert result["score"] is None and not result.get("surface_score")
    assert not result["visible_defects"]


@pytest.mark.parametrize("evidence, expected", [
    (["none", "none", "none", "unclear"], "no_clear_wear"),
    (["none", "none", "unclear", "unclear"], None),
    (["none", "none", "surface_scratch", "surface_scratch", "none"], "light_wear"),
    (["none", "none", "fracture_line", "none", "unclear"], None),
])
def test_separate_views_require_enough_consistent_evidence(evidence, expected):
    angles = {i: [label] for i, label in enumerate(["lid", "screen", "ports", "bottom"])}
    images = {i: (i+1, Image.open(BytesIO(photo()))) for i in angles}
    with patch.object(vision, "ask_model", side_effect=[{"evidence": e} for e in evidence]):
        assert vision.surface_review(images, angles, []) == expected
