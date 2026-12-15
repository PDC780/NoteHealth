"""Fit two experimental patch classifiers and report results on held-out laptops."""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


def describe(image):
    a = np.asarray(ImageOps.grayscale(image.resize((48, 48))), dtype=np.float64) / 255
    dy, dx = np.gradient(a)
    magnitude = np.hypot(dx, dy)
    direction = np.mod(np.arctan2(dy, dx), np.pi)
    features = []
    for y in range(0, 48, 12):
        for x in range(0, 48, 12):
            tile = np.s_[y:y + 12, x:x + 12]
            bins, _ = np.histogram(direction[tile], bins=8, range=(0, np.pi), weights=magnitude[tile])
            features.extend(bins / (np.linalg.norm(bins) + 1e-8))
            features.extend((a[tile].mean(), a[tile].std(), magnitude[tile].mean()))
    return features


def read_samples(manifest, extractor=describe):
    partitions = {}
    source_partitions = {}
    for row in json.loads(manifest.read_text(encoding="utf-8-sig")):
        split = row["split"]
        if split not in ("train", "test"):
            raise ValueError(f"Unknown split {split}")
        file = (manifest.parent / row["image"]).resolve()
        if (partitions.setdefault(row["laptop_id"], split) != split
                or source_partitions.setdefault(file, split) != split):
            raise ValueError("A laptop or source file appears in multiple splits")
        with Image.open(file) as raw:
            image = ImageOps.exif_transpose(raw)
            if row.get("preview_max"):
                image.thumbnail(tuple(row["preview_max"]))
            x0, y0, x1, y1 = row["box"]
            if not (0 <= x0 < x1 <= image.width and 0 <= y0 < y1 <= image.height):
                raise ValueError(f"Annotation outside image: {row['id']}")
            patch = image.crop(row["box"]).convert("RGB")
        yield row, extractor(patch)


def pretrained_feature_batch(state=None):
    import torch
    import torch.nn.functional as functional
    from torchvision.models import ResNet18_Weights, resnet18
    from torchvision.models.feature_extraction import create_feature_extractor
    from torchvision.transforms.functional import normalize, to_tensor

    weights = ResNet18_Weights.DEFAULT
    preprocessing = weights.transforms()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    network = create_feature_extractor(
        resnet18(weights=weights if state is None else None).eval(),
        return_nodes={"layer1": "fine", "layer2": "middle", "layer3": "coarse"},
    ).to(device)

    if state is not None:
        network.load_state_dict(state)

    @torch.inference_mode()
    def batch(images):
        x = torch.stack([to_tensor(image.resize((128, 128), Image.Resampling.BILINEAR))
                         for image in images]).to(device)
        x = normalize(x, preprocessing.mean, preprocessing.std)
        features = [functional.adaptive_avg_pool2d(layer, (2, 2)).flatten(1)
                    for layer in network(x).values()]
        return torch.cat(features, dim=1).cpu().numpy()

    batch.network = network
    return batch


def pretrained_features():
    batch = pretrained_feature_batch()
    return lambda image: batch([image])[0]


def fit_task(samples):
    train = [(r, x) for r, x in samples if r["split"] == "train"]
    test = [(r, x) for r, x in samples if r["split"] == "test"]
    if {r["defect"] for r, _ in train} != {False, True} or not test:
        raise ValueError("Each task needs both classes in training and a held-out test")
    model = make_pipeline(StandardScaler(), LogisticRegression(C=0.1, class_weight="balanced"))
    model.fit([x for _, x in train], [r["defect"] for r, _ in train])
    scaler, estimator = model.steps[0][1], model.steps[1][1]
    weights = {"mean": scaler.mean_.tolist(), "scale": scaler.scale_.tolist(),
               "coefficients": estimator.coef_[0].tolist(), "intercept": float(estimator.intercept_[0])}
    checks = []
    for (row, _), probability in zip(test, model.predict_proba([x for _, x in test])[:, 1]):
        decision = "defect" if probability >= 0.8 else "no_defect" if probability <= 0.2 else "unclear"
        checks.append({"id": row["id"], "expected_defect": row["defect"],
                       "label": row["label"], "defect_model_score": round(float(probability), 4),
                       "decision": decision})
    return weights, {"train_patches": len(train), "test_patches": len(test),
                     "train_laptops": len({r["laptop_id"] for r, _ in train}),
                     "test_laptops": len({r["laptop_id"] for r, _ in test}), "test": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output_prefix", type=Path)
    parser.add_argument("--features", choices=("gradient", "resnet18"), default="gradient")
    args = parser.parse_args()
    extractor = pretrained_features() if args.features == "resnet18" else describe
    samples = list(read_samples(args.manifest, extractor))
    weights, reports = {}, {}
    for task in sorted({r["task"] for r, _ in samples}):
        weights[task], reports[task] = fit_task([(r, x) for r, x in samples if r["task"] == task])
    report = {"scope": "Manually cropped regions. Scores are uncalibrated. No whole-photo localization.",
              "features": args.features,
              "thresholds": {"no_defect_max": 0.2, "defect_min": 0.8}, "tasks": reports}
    for suffix, data in (("-weights.json", weights), ("-report.json", report)):
        file = args.output_prefix.with_name(args.output_prefix.name + suffix)
        file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
