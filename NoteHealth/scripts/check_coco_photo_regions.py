"""Measure whether a pretrained COCO detector can route laptop photo regions."""

import argparse
import json
from pathlib import Path

import torch
from PIL import Image, ImageOps
from torchvision.models.detection import (
    FasterRCNN_MobileNet_V3_Large_320_FPN_Weights, fasterrcnn_mobilenet_v3_large_320_fpn,
)
from torchvision.transforms.functional import to_tensor


@torch.inference_mode()
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    weights = FasterRCNN_MobileNet_V3_Large_320_FPN_Weights.DEFAULT
    names = weights.meta["categories"]
    net = fasterrcnn_mobilenet_v3_large_320_fpn(weights=weights).eval().to(device)
    rows = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
    report = {}
    for row in rows:
        if row["split"] != "test":
            continue
        with Image.open(args.manifest.parent / row["image"]) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1280, 1280))
        prediction = net([to_tensor(image).to(device)])[0]
        boxes = prediction["boxes"].cpu() / torch.tensor(image.size * 2)
        regions = []
        for box, label, score in zip(boxes.tolist(), prediction["labels"].tolist(),
                                     prediction["scores"].tolist()):
            if names[label] not in {"laptop", "keyboard"} or score < 0.3:
                continue
            covers = []
            for defect in row["defects"]:
                x0, y0, x1, y1 = defect["box"]
                x, y = (x0 + x1) / 2, (y0 + y1) / 2
                if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                    covers.append(defect["kind"])
            regions.append({"region": names[label], "box": box, "score": score,
                            "defect_centers_inside": covers})
        report[row["case"]] = regions
        print(row["case"], regions, flush=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
