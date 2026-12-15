"""Fit key verification with local context and evaluate fixed detector proposals."""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from train_defect_patch_pilot import pretrained_feature_batch


def describe(image, boxes, extract, context):
    crops = [image.crop(box) for box in boxes]
    regions = []
    for left, top, right, bottom in boxes:
        width, height = right - left, bottom - top
        regions.append(image.crop((max(0, left - width), max(0, top - height),
                                   min(image.width, right + width), min(image.height, bottom + height))))
    detail = extract(crops)
    if not context:
        return detail
    surroundings = extract(regions)
    return np.concatenate((detail, detail - surroundings), axis=1)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("patches", type=Path)
    parser.add_argument("photos", type=Path)
    parser.add_argument("candidates", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    proposals = read_json(args.candidates)
    photos = {row["case"]: row for row in read_json(args.photos) if row["split"] == "test"}
    holdout = {row["laptop_id"] for row in photos.values()}
    heldout_paths = {(args.photos.parent / row["image"]).resolve() for row in photos.values()}
    patches = []
    for row in read_json(args.patches):
        if row["task"] == "keyboard" and row["split"] == "train":
            path = (args.patches.parent / row["image"]).resolve()
            if row["laptop_id"] in holdout or path in heldout_paths:
                parser.error("A held-out device or image is used for training")
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source).convert("RGB")
            if row.get("preview_max"):
                image.thumbnail(row["preview_max"])
            patches.append((image, row["box"], row["defect"]))
    extract = pretrained_feature_batch()
    report = {}
    for context in (False, True):
        train = [describe(image, [box], extract, context)[0] for image, box, _ in patches]
        model = make_pipeline(StandardScaler(), LogisticRegression(C=0.1, class_weight="balanced"))
        model.fit(train, [defect for _, _, defect in patches])
        scored = []
        for case, candidates in proposals.items():
            if not candidates:
                continue
            with Image.open(args.photos.parent / photos[case]["image"]) as source:
                image = ImageOps.exif_transpose(source).convert("RGB")
            reduced = image.copy()
            reduced.thumbnail((1280, 1280))
            scale = (image.width / reduced.width, image.height / reduced.height) * 2
            boxes = [tuple(x * factor for x, factor in zip(row["box"], scale)) for row in candidates]
            scores = model.predict_proba(describe(image, boxes, extract, context))[:, 1]
            scored.extend({"case": case, "box": row["box"], "matched": row["matched"],
                           "score": round(float(score), 4)} for row, score in zip(candidates, scores))
        thresholds = {}
        for cutoff in (0.50, 0.6, 0.7, 0.8, 0.9):
            accepted = [row for row in scored if row["score"] >= cutoff]
            thresholds[str(cutoff)] = {"matched": sum(row["matched"] for row in accepted),
                                       "false_positives": sum(not row["matched"] for row in accepted)}
        report["context" if context else "patch"] = {"thresholds": thresholds, "predictions": scored}
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
