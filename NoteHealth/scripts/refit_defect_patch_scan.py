"""Refit patch classifiers with high-scoring windows from known clean training photos."""

import argparse
import json
from pathlib import Path

import torch
from PIL import Image, ImageOps
from torchvision.ops import nms

from evaluate_defect_patch_scan import WINDOW_SIZES, score_windows, windows
from train_defect_patch_pilot import fit_task, pretrained_feature_batch, read_samples


def mine(row, manifest, task, coefficients, extractor, count):
    with Image.open(manifest.parent / row["image"]) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    boxes = list(windows(*image.size, WINDOW_SIZES[task]))
    scores = score_windows(image, boxes, coefficients, extractor)
    selected = nms(torch.tensor(boxes, dtype=torch.float32), scores.float(), 0.3)[:count]
    regions = [image.crop(boxes[index]) for index in selected]
    for index, feature in zip(selected, extractor(regions)):
        yield {
            "id": f"{row['case']}-{task}-{int(index)}",
            "laptop_id": row["laptop_id"], "split": "train", "task": task,
            "defect": False, "label": "high-scoring window from clean training photo",
        }, feature


def positive_variants(manifest):
    for row in json.loads(manifest.read_text(encoding="utf-8-sig")):
        if row["split"] != "train" or not row["defect"]:
            continue
        x0, y0, x1, y1 = row["box"]
        width, height = x1 - x0, y1 - y0
        for index, (dx, dy, padding) in enumerate((
            (0.12, 0, 0), (-0.12, 0, 0), (0, 0.12, 0), (0, -0.12, 0),
            (0, 0, 0.18), (0, 0, -0.08),
        )):
            with Image.open(manifest.parent / row["image"]) as source:
                image = ImageOps.exif_transpose(source)
                if row.get("preview_max"):
                    image.thumbnail(tuple(row["preview_max"]))
                box = (
                    max(0, round(x0 + (dx - padding) * width)),
                    max(0, round(y0 + (dy - padding) * height)),
                    min(image.width, round(x1 + (dx + padding) * width)),
                    min(image.height, round(y1 + (dy + padding) * height)),
                )
                patch = image.crop(box).convert("RGB")
            yield dict(row, id=f"{row['id']}-shift-{index}"), patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("patches", type=Path)
    parser.add_argument("photos", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--clean-case", action="append", required=True)
    parser.add_argument("--augment-positives", action="store_true")
    args = parser.parse_args()
    photos = json.loads(args.photos.read_text(encoding="utf-8-sig"))
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    extractor = pretrained_feature_batch()
    samples = list(read_samples(args.patches, lambda image: extractor([image])[0]))
    if args.augment_positives:
        variants = list(positive_variants(args.patches))
        for start in range(0, len(variants), 64):
            batch = variants[start:start + 64]
            samples.extend(zip((row for row, _ in batch),
                               extractor([image for _, image in batch])))
    test_devices = {row["laptop_id"] for row in photos if row["split"] == "test"}
    test_devices.update(row["laptop_id"] for row, _ in samples if row["split"] == "test")
    clean = [row for row in photos if row["case"] in args.clean_case]
    if len(clean) != len(set(args.clean_case)) or any(
        row["split"] != "train" or row["defects"] or row["laptop_id"] in test_devices
        for row in clean
    ):
        parser.error("Clean cases must be distinct, unmarked training photos on training devices")
    fitted, reports = {}, {}
    for task, coefficients in baseline.items():
        observations = [(row, features) for row, features in samples if row["task"] == task]
        for row in clean:
            observations.extend(mine(row, args.photos, task, coefficients, extractor, count=12))
        fitted[task], reports[task] = fit_task(observations)
        print(task, reports[task], flush=True)
    args.output.write_text(json.dumps(fitted) + "\n", encoding="utf-8")
    args.output.with_suffix(".report.json").write_text(json.dumps(reports, indent=2) + "\n",
                                                      encoding="utf-8")


if __name__ == "__main__":
    main()
