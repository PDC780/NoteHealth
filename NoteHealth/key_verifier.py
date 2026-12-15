"""Optional local second opinion on missing keycaps. Never generates a key name."""
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np
import torch
from torchvision.models.detection import fasterrcnn_resnet50_fpn
from torchvision.models.detection.anchor_utils import AnchorGenerator
from torchvision.ops import nms

from scripts.train_defect_patch_pilot import pretrained_feature_batch
from scripts.train_exterior_detector import CLASSES, tiles, image_tensor

_lock = Lock()


class KeyVerifier:
    def __init__(self, directory):
        state = torch.load(directory / "verifier.pt", map_location="cpu", weights_only=True)
        detector = torch.load(directory / "detector.pt", map_location="cpu", weights_only=True)
        if (state["version"] != 7 or tuple(detector["classes"]) != CLASSES
                or detector["backbone"] != "resnet50" or not detector["small_defects"]):
            raise ValueError("Incompatible key verifier weights")
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.extract = pretrained_feature_batch(state["backbone"])
        self.coef, self.bias = state["coef"].numpy(), state["bias"]
        model = fasterrcnn_resnet50_fpn(
            weights=None, weights_backbone=None, num_classes=len(CLASSES),
            min_size=512, max_size=896, box_detections_per_img=30, box_score_thresh=.15,
        )
        model.rpn.anchor_generator = AnchorGenerator(
            ((8,), (16,), (32,), (64,), (128,)), model.rpn.anchor_generator.aspect_ratios
        )
        model.load_state_dict(detector["model"])
        self.model = model.eval().to(self.device)

    @torch.inference_mode()
    def regions(self, image):
        boxes, scores = [], []
        for x, y, tile in tiles(image, dense=True):
            pred = self.model([image_tensor(tile, self.device)])[0]
            use = pred["labels"] == CLASSES.index("missing_key")
            boxes.append(pred["boxes"][use].cpu() + torch.tensor([x, y, x, y]))
            scores.append(pred["scores"][use].cpu())
        boxes, scores = torch.cat(boxes), torch.cat(scores)
        keep = nms(boxes, scores, .45)
        if not len(keep):
            return []
        boxes = boxes[keep]
        crops = [image.crop(b) for b in boxes.tolist()]
        features = np.concatenate([self.extract(crops[i:i+48]) for i in range(0, len(crops), 48)])
        probs = torch.sigmoid(torch.from_numpy(features @ self.coef + self.bias))
        return [(box, float(score)) for box, score in zip(boxes.tolist(), probs)]


@lru_cache(maxsize=1)
def _load(directory):
    return KeyVerifier(Path(directory))



# This is a conservative decision score chosen on development photos, not a probability.
MIN_SCORE = .995


def candidate(image, directory):
    with _lock:
        regions = _load(directory).regions(image)
    box, score = max(regions, key=lambda item: item[1], default=(None, 0.))
    if score < MIN_SCORE:
        return None, score
    x, y, u, v = box
    dx, dy = (u - x) * 1.25, (v - y) * 1.25
    return image.crop((max(0, x-dx), max(0, y-dy),
                       min(image.width, u+dx), min(image.height, v+dy))), score
