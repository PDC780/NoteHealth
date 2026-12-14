"""Train an offline verifier of missing-key proposals, holding out full devices."""
import argparse
import hashlib
import json
from pathlib import Path
import random

import numpy as np
from PIL import Image, ImageEnhance, ImageOps
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
import torch

from train_defect_patch_pilot import pretrained_feature_batch


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def augment(image, box, rng):
    yield image.crop(box)
    x, y, u, v = box
    for _ in range(12):
        dx, dy = u-x, v-y
        region = (max(0, x-dx*rng.uniform(-.08,.22)), max(0, y-dy*rng.uniform(-.08,.22)),
                  min(image.width, u+dx*rng.uniform(-.08,.22)), min(image.height, v+dy*rng.uniform(-.08,.22)))
        patch = image.crop(region)
        if rng.random() < .5:
            patch = ImageOps.mirror(patch)
        patch = ImageEnhance.Brightness(patch).enhance(rng.uniform(.55, 1.4))
        patch = ImageEnhance.Contrast(patch).enhance(rng.uniform(.65, 1.5))
        patch = ImageEnhance.Color(patch).enhance(rng.uniform(0, 1.5))
        size = rng.choice((22, 32, 48, 96))
        patch.thumbnail((size, size))
        yield patch


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).digest()


def train(patches, photos, destination):
    rng = random.Random(147)
    tests = [r for r in read(photos) if r["split"] == "test"]
    held_out = {r["laptop_id"] for r in tests}
    hashes = {fingerprint(photos.parent / r["image"]) for r in tests}
    if not tests:
        raise ValueError("Missing validation set")
    rows = [r for r in read(patches) if r["split"] == "train" and r["task"] == "keyboard"]
    crops, labels = [], []
    sources = set()
    for r in rows:
        path = (patches.parent / r["image"]).resolve()
        digest = fingerprint(path)
        if r["laptop_id"] in held_out or digest in hashes:
            raise ValueError("Training device or image also used for evaluation")
        sources.add(digest)
        with Image.open(path) as raw:
            image = ImageOps.exif_transpose(raw).convert("RGB")
        if r.get("preview_max"):
            image.thumbnail(r["preview_max"])
        x,y,u,v = r["box"]
        if not (0 <= x < u <= image.width and 0 <= y < v <= image.height):
            raise ValueError(r["id"])
        for crop in augment(image, r["box"], rng):
            crops.append(crop)
            labels.append(r["defect"])
    extract = pretrained_feature_batch()
    features = np.concatenate([extract(crops[i:i+48]) for i in range(0, len(crops), 48)])
    scale = StandardScaler().fit(features)
    clf = LogisticRegression(C=.025, class_weight="balanced", max_iter=1000)
    clf.fit(scale.transform(features), labels)
    coef = clf.coef_[0] / scale.scale_
    stats = dict(devices=len({r["laptop_id"] for r in rows}), photos=len(sources),
                 positive=sum(r["defect"] for r in rows), regions=len(rows),
                 augmented_total=len(crops), evaluation_photos=len(tests))
    torch.save(dict(version=7, stats=stats, backbone=extract.network.state_dict(),
                    coef=torch.tensor(coef), bias=float(clf.intercept_[0]-scale.mean_@coef)), destination)
    print(json.dumps(stats))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("patches", "photos", "destination"):
        parser.add_argument(name, type=Path)
    train(**vars(parser.parse_args()))
