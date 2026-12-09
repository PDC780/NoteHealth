"""Score the fixed patch classifiers on complete held-out photographs."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps
from torchvision.ops import box_iou, nms

from train_defect_patch_pilot import pretrained_feature_batch


WINDOW_SIZES = {
    "keyboard": ((0.04, 0.025), (0.06, 0.025), (0.07, 0.04), (0.10, 0.06), (0.16, 0.12)),
    "housing": ((0.08, 0.06), (0.16, 0.09), (0.24, 0.15), (0.32, 0.24)),
}
LABELS = {"keyboard": "missing_key", "housing": "housing_damage"}


def windows(width, height, scales, stride_fraction=0.5):
    for relative_width, relative_height in scales:
        w = max(1, round(width * relative_width))
        h = max(1, round(height * relative_height))
        xs = sorted(set(range(0, width - w + 1, max(1, int(w * stride_fraction)))) | {width - w})
        ys = sorted(set(range(0, height - h + 1, max(1, int(h * stride_fraction)))) | {height - h})
        yield from ((x, y, x + w, y + h) for y in ys for x in xs)


def score_windows(image, boxes, coefficients, extractor):
    mean = np.array(coefficients["mean"])
    slope = np.array(coefficients["coefficients"]) / np.array(coefficients["scale"])
    bias = coefficients["intercept"] - mean @ slope
    logits = []
    for start in range(0, len(boxes), 64):
        patches = [image.crop(box) for box in boxes[start:start + 64]]
        logits.extend(extractor(patches) @ slope + bias)
    return torch.sigmoid(torch.tensor(logits))


def evaluate(image, task, coefficients, extractor, expected, region=None):
    if region is None:
        boxes = list(windows(*image.size, WINDOW_SIZES[task]))
    else:
        x0, y0, x1, y1 = [round(a * b) for a, b in zip(region, image.size * 2)]
        scales = [(w * image.width / (x1 - x0), h * image.height / (y1 - y0))
                  for w, h in WINDOW_SIZES[task]
                  if w * image.width <= x1 - x0 and h * image.height <= y1 - y0]
        boxes = [(left + x0, top + y0, right + x0, bottom + y0)
                 for left, top, right, bottom in windows(x1 - x0, y1 - y0, scales, 0.3)]
        if not boxes:
            return {"skipped": "detected region is smaller than the scan windows"}
    scores = score_windows(image, boxes, coefficients, extractor)
    coordinates = torch.tensor(boxes, dtype=torch.float32)
    coordinates /= torch.tensor(image.size * 2)
    kept = nms(coordinates, scores.float(), 0.30)
    overlaps = box_iou(coordinates, torch.tensor(expected).reshape(-1, 4))
    results = {}
    for threshold in (0.8, 0.95, 0.99):
        unmatched = set(range(len(expected)))
        false_positives = 0
        for index in kept[scores[kept] >= threshold]:
            matches = [target for target in unmatched if overlaps[index, target] >= 0.5]
            if matches:
                unmatched.remove(max(matches, key=lambda target: overlaps[index, target]))
            else:
                false_positives += 1
        results[str(threshold)] = {
            "found": len(expected) - len(unmatched), "false_positives": false_positives
        }
    return {
        "windows": len(boxes), "expected": len(expected), "thresholds": results,
        "best_overlapping_score": [
            round(float(scores[overlaps[:, i] >= 0.5].max()), 4)
            if (overlaps[:, i] >= 0.5).any() else None for i in range(len(expected))
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("weights", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--keyboard-regions", type=Path)
    args = parser.parse_args()
    weights = json.loads(args.weights.read_text(encoding="utf-8"))
    regions = (json.loads(args.keyboard_regions.read_text(encoding="utf-8"))
               if args.keyboard_regions else None)
    extractor = pretrained_feature_batch()
    report = {}
    for row in json.loads(args.manifest.read_text(encoding="utf-8-sig")):
        if row["split"] != "test":
            continue
        with Image.open(args.manifest.parent / row["image"]) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
        for task, kind in LABELS.items():
            region = None
            if regions is not None:
                if task != "keyboard":
                    continue
                region = next((hit["box"] for hit in regions.get(row["case"], [])
                               if hit["region"] == "keyboard"), None)
                if region is None:
                    report[row["case"]] = {task: {"skipped": "keyboard region unavailable"}}
                    continue
            expected = [item["box"] for item in row["defects"] if item["kind"] == kind]
            result = evaluate(image, task, weights[task], extractor, expected, region)
            report.setdefault(row["case"], {})[task] = result
            print(row["case"], task, result, flush=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
