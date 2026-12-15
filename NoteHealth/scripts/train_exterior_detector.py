"""Fit and evaluate a boxed-defect detector on separate laptops."""

import argparse
import hashlib
import json
from pathlib import Path
import random

from PIL import Image, ImageEnhance, ImageOps
import torch
from torchvision.models.detection import (
    FasterRCNN_MobileNet_V3_Large_320_FPN_Weights, fasterrcnn_mobilenet_v3_large_320_fpn,
    FasterRCNN_ResNet50_FPN_Weights, fasterrcnn_resnet50_fpn,
)
from torchvision.models.detection.anchor_utils import AnchorGenerator
from torchvision.models.detection.faster_rcnn import FastRCNNPredictor
from torchvision.ops import batched_nms, box_iou
from torchvision.transforms.functional import pil_to_tensor


CLASSES = ("background", "missing_key", "housing_damage", "screen_crack")


def load_manifest(path):
    examples = {"train": [], "test": []}
    groups, hashes = {}, {}
    for row in json.loads(path.read_text(encoding="utf-8-sig")):
        image_path = (path.parent / row["image"]).resolve()
        with Image.open(image_path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1280, 1280))
        fingerprint = (image.size, hashlib.sha256(image.tobytes()).digest())
        split = row["split"]
        if (groups.setdefault(row["laptop_id"], split) != split
                or hashes.setdefault(fingerprint, split) != split):
            raise ValueError(f"Image or laptop reused in distinct splits: {image_path}")
        if split == "train" and not row.get("training_basis"):
            raise ValueError(f"Training basis is missing: {image_path}")
        width, height = image.size
        boxes, labels = [], []
        for item in row["defects"]:
            x0, y0, x1, y1 = item["box"]
            if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                raise ValueError(f"Invalid normalized box: {item}")
            boxes.append([x0 * width, y0 * height, x1 * width, y1 * height])
            labels.append(CLASSES.index(item["kind"]))
        examples[split].append((row["case"], row["laptop_id"], image, target(boxes, labels)))
    if not all(examples.values()):
        raise ValueError("Both splits need examples")
    return examples


def target(boxes, labels):
    return {"boxes": torch.as_tensor(boxes, dtype=torch.float32).reshape(-1, 4),
            "labels": torch.as_tensor(labels, dtype=torch.int64)}


def tiles(image, dense=False):
    yield 0, 0, image
    width, height = image.size
    w, h = round(width * .6), round(height * .6)
    if min(w, h) < 120:
        return
    for x, y in ((0, 0), (width - w, 0), (0, height - h), (width - w, height - h)):
        yield x, y, image.crop((x, y, x + w, y + h))
    if dense:
        for fraction in (.35, .50):
            w, h = round(width * fraction), round(height * fraction)
            for yi in range(4):
                for xi in range(4):
                    x = round((width - w) * xi / 3)
                    y = round((height - h) * yi / 3)
                    yield x, y, image.crop((x, y, x + w, y + h))


def object_tiles(image, boxes):
    for left, top, right, bottom in boxes:
        width, height = right - left, bottom - top
        x, y = max(0, round(left - width)), max(0, round(top - height))
        end_x = min(image.width, round(right + width))
        end_y = min(image.height, round(bottom + height))
        yield x, y, image.crop((x, y, end_x, end_y))


def training_views(examples, focus_small=False):
    for _, _, image, labels in examples:
        boxes_in_image = labels["boxes"].tolist()
        regions = list(tiles(image))
        if focus_small:
            regions.extend(object_tiles(image, boxes_in_image))
        for x, y, tile in regions:
            w, h = tile.size
            boxes, kinds, partial = [], [], False
            for box, label in zip(boxes_in_image, labels["labels"].tolist()):
                left, top, right, bottom = box
                if left >= x and top >= y and right <= x + w and bottom <= y + h:
                    boxes.append([left - x, top - y, right - x, bottom - y])
                    kinds.append(label)
                elif right > x and bottom > y and left < x + w and top < y + h:
                    partial = True
            if not partial:
                yield tile, target(boxes, kinds)


def image_tensor(image, device):
    return pil_to_tensor(image).to(device, dtype=torch.float32).div_(255)


@torch.inference_mode()
def evaluate(model, samples, device, cutoffs=(.25, .50), dense=False, min_tile_support=1):
    model.eval()
    report = {}
    for mode in ("full", "tiled"):
        cases = []
        for case, _, image, truth in samples:
            images = list(tiles(image, dense=dense)) if mode == "tiled" else [(0, 0, image)]
            boxes, scores, labels, views = [], [], [], []
            maximum_score = 0.0
            for view, (x, y, tile) in enumerate(images):
                output = model([image_tensor(tile, device)])[0]
                if len(output["scores"]):
                    maximum_score = max(maximum_score, output["scores"].max().item())
                use = output["scores"] >= min(cutoffs)
                boxes.append(output["boxes"][use].cpu() + torch.tensor([x, y, x, y]))
                scores.append(output["scores"][use].cpu())
                labels.append(output["labels"][use].cpu())
                views.append(torch.full_like(labels[-1], view))
            boxes, scores, labels, views = map(torch.cat, (boxes, scores, labels, views))
            cases.append((case, truth, boxes, scores, labels, views, maximum_score))
        report[mode] = {}
        for cutoff in cutoffs:
            filtered = []
            for case, truth, boxes, scores, labels, views, maximum_score in cases:
                indices = (scores >= cutoff).nonzero(as_tuple=True)[0]
                if mode == "tiled" and min_tile_support > 1 and len(indices):
                    overlaps = box_iou(boxes[indices], boxes[indices]) >= .5
                    agrees = overlaps & (labels[indices, None] == labels[None, indices])
                    supported = [index for index, peers in zip(indices, agrees)
                                 if views[indices[peers]].unique().numel() >= min_tile_support]
                    indices = torch.stack(supported) if supported else indices[:0]
                keep = indices[batched_nms(boxes[indices], scores[indices], labels[indices], .45)]
                filtered.append((case, truth, boxes[keep], scores[keep], labels[keep], maximum_score))
            report[mode][str(cutoff)] = score_cases(filtered, cutoff)
    return report


def score_cases(cases, cutoff):
    results = []
    for name, truth, boxes, scores, labels, maximum_score in cases:
        used = set()
        claims = []
        for box, score, label in zip(boxes[scores >= cutoff], scores[scores >= cutoff],
                                      labels[scores >= cutoff]):
            overlaps = box_iou(box[None], truth["boxes"])[0]
            eligible = [i for i in range(len(overlaps)) if i not in used
                        and truth["labels"][i] == label and overlaps[i] >= .5]
            if eligible:
                used.add(max(eligible, key=lambda i: overlaps[i]))
            claims.append({"kind": CLASSES[int(label)], "score": round(float(score), 3),
                           "box": [round(float(v), 1) for v in box], "matched": bool(eligible)})
        results.append({"case": name, "found": len(used), "missed": len(truth["boxes"]) - len(used),
                        "false_positives": len(claims) - len(used), "predictions": claims,
                        "maximum_score": round(maximum_score, 4)})
    return {"totals": {field: sum(row[field] for row in results)
                       for field in ("found", "missed", "false_positives")}, "cases": results}


@torch.inference_mode()
def diagnose_proposals(model, samples, device, dense=False):
    model.eval()
    report = {}
    for case, _, image, target in samples:
        rows = [{"kind": CLASSES[int(label)], "proposal_iou": 0.0, "oracle_class_score": 0.0}
                for label in target["labels"]]
        for x, y, tile in tiles(image, dense=dense):
            local = target["boxes"] - torch.tensor([x, y, x, y])
            w, h = tile.size
            contained = ((local[:, :2] >= 0).all(dim=1)
                         & (local[:, 2:] <= torch.tensor([w, h])).all(dim=1))
            if not contained.any():
                continue
            images, _ = model.transform([image_tensor(tile, device)], None)
            features = model.backbone(images.tensors)
            proposals, _ = model.rpn(images, features)
            height, width = images.image_sizes[0]
            true_boxes = local[contained].to(device) * torch.tensor(
                [width / w, height / h, width / w, height / h], device=device)
            overlaps = box_iou(true_boxes, proposals[0])
            best_ious = overlaps.amax(dim=1) if overlaps.shape[1] else torch.zeros(len(true_boxes))
            pooled = model.roi_heads.box_roi_pool(features, [true_boxes], images.image_sizes)
            logits, _ = model.roi_heads.box_predictor(model.roi_heads.box_head(pooled))
            probabilities = logits.softmax(dim=1)
            for i, index in enumerate(contained.nonzero(as_tuple=True)[0].tolist()):
                row = rows[index]
                score = probabilities[i, int(target["labels"][index])].item()
                row["proposal_iou"] = max(row["proposal_iou"], round(best_ious[i].item(), 4))
                row["oracle_class_score"] = max(row["oracle_class_score"], round(score, 4))
        report[case] = rows
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--steps", type=int, default=90)
    parser.add_argument("--small-defects", action="store_true")
    parser.add_argument("--backbone", choices=("mobilenet", "resnet50"), default="mobilenet")
    parser.add_argument("--focus-training", action="store_true")
    parser.add_argument("--vary-lighting", action="store_true")
    parser.add_argument("--small-target-weight", type=float, default=1.0)
    parser.add_argument("--unfreeze-at", type=int, help="Unfreeze the final backbone block after this many steps")
    checkpoint_mode = parser.add_mutually_exclusive_group()
    checkpoint_mode.add_argument("--evaluate-checkpoint", type=Path)
    checkpoint_mode.add_argument("--initialize-checkpoint", type=Path)
    parser.add_argument("--diagnose-proposals", action="store_true")
    parser.add_argument("--dense-eval", action="store_true")
    parser.add_argument("--min-tile-support", type=int, default=1)
    parser.add_argument("--cutoffs", type=float, nargs="+", default=(.25, .50))
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    examples = load_manifest(args.manifest)
    views = list(training_views(examples["train"], focus_small=args.focus_training))
    print({split: len(rows) for split, rows in examples.items()}, "training views", len(views), flush=True)
    if args.validate_only:
        return
    if args.steps < 1:
        parser.error("--steps must be positive")
    if args.min_tile_support < 1:
        parser.error("--min-tile-support must be positive")
    if not 0 < args.small_target_weight < float("inf"):
        parser.error("--small-target-weight must be a finite positive number")
    if args.unfreeze_at is not None and not 0 < args.unfreeze_at < args.steps:
        parser.error("--unfreeze-at must be between zero and --steps")
    if any(not .01 <= cutoff <= 1 for cutoff in args.cutoffs):
        parser.error("--cutoffs must be between .01 and 1")
    if args.diagnose_proposals and not args.evaluate_checkpoint:
        parser.error("--diagnose-proposals requires --evaluate-checkpoint")
    checkpoint = None
    initial_weights = args.evaluate_checkpoint or args.initialize_checkpoint
    if initial_weights:
        checkpoint = torch.load(initial_weights, weights_only=True, map_location="cpu")
        if tuple(checkpoint["classes"]) != CLASSES:
            parser.error("Checkpoint classes do not match the manifest labels")
        args.small_defects = checkpoint["small_defects"]
        args.backbone = checkpoint.get("backbone", "mobilenet")
    torch.manual_seed(42)
    random.seed(42)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tuning = {"min_size": 512, "max_size": 896, "box_fg_iou_thresh": .4, "box_bg_iou_thresh": .4,
              "rpn_fg_iou_thresh": .5, "rpn_bg_iou_thresh": .25} if args.small_defects else {}
    if args.backbone == "resnet50":
        factory = fasterrcnn_resnet50_fpn
        pretrained = FasterRCNN_ResNet50_FPN_Weights.DEFAULT
    else:
        factory = fasterrcnn_mobilenet_v3_large_320_fpn
        pretrained = FasterRCNN_MobileNet_V3_Large_320_FPN_Weights.DEFAULT
    model = factory(
        weights=None if checkpoint else pretrained,
        weights_backbone=None, trainable_backbone_layers=None if checkpoint else 0,
        box_detections_per_img=30, box_score_thresh=.01, **tuning
    )
    if args.small_defects:
        if args.backbone == "resnet50":
            sizes = ((8,), (16,), (32,), (64,), (128,))
        else:
            sizes = tuple((12, 24, 48, 96, 192) for _ in model.rpn.anchor_generator.sizes)
        model.rpn.anchor_generator = AnchorGenerator(sizes, model.rpn.anchor_generator.aspect_ratios)
    features = model.roi_heads.box_predictor.cls_score.in_features
    model.roi_heads.box_predictor = FastRCNNPredictor(features, len(CLASSES))
    if checkpoint:
        model.load_state_dict(checkpoint["model"])
    if args.evaluate_checkpoint:
        model.to(device)
        if args.diagnose_proposals:
            report = diagnose_proposals(model, examples["test"], device, dense=args.dense_eval)
        else:
            report = evaluate(model, examples["test"], device, args.cutoffs,
                              dense=args.dense_eval, min_tile_support=args.min_tile_support)
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "metrics.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return
    model.to(device).train()
    model.backbone.requires_grad_(False).eval()
    parameters = [p for p in model.parameters() if p.requires_grad]
    learning_rate = 1e-4 if args.initialize_checkpoint else 5e-4
    optimizer = torch.optim.SGD(parameters, lr=learning_rate, momentum=.9, weight_decay=5e-4)
    positives = [sample for sample in views if len(sample[1]["boxes"])]
    if args.focus_training:
        groups = [[sample for sample in positives if kind in sample[1]["labels"]]
                  for kind in range(1, len(CLASSES))]
        groups = [group for group in groups if group]
    else:
        groups = [positives]
    negatives = [sample for sample in views if not len(sample[1]["boxes"])]
    weights_by_group = {}
    if args.small_target_weight != 1.0:
        for group in groups:
            weights = []
            for image, targets in group:
                sizes = targets["boxes"][:, 2:] - targets["boxes"][:, :2]
                fractions = sizes.prod(dim=1) / (image.width * image.height)
                weights.append(args.small_target_weight if float(fractions.min()) <= .01 else 1.0)
            weights_by_group[id(group)] = weights
    for step in range(args.steps):
        if step == args.unfreeze_at:
            block = list(model.backbone.body.children())[-1]
            block.requires_grad_(True)
            backbone_parameters = list(block.parameters())
            parameters.extend(backbone_parameters)
            optimizer.add_param_group({"params": backbone_parameters, "lr": 5e-5})
            print("Unfroze the final backbone block", flush=True)
        source = random.choice(groups) if step % 3 != 2 or not negatives else negatives
        if id(source) in weights_by_group:
            image, labels = random.choices(source, weights=weights_by_group[id(source)])[0]
        else:
            image, labels = random.choice(source)
        if random.random() < .5:
            image = ImageOps.mirror(image)
            boxes = labels["boxes"].clone()
            boxes[:, [0, 2]] = image.width - boxes[:, [2, 0]]
            labels = {**labels, "boxes": boxes}
        if args.vary_lighting:
            image = ImageEnhance.Brightness(image).enhance(random.uniform(.65, 1.3))
            image = ImageEnhance.Contrast(image).enhance(random.uniform(.75, 1.25))
        optimizer.zero_grad(set_to_none=True)
        losses = model([image_tensor(image, device)], [{k: v.to(device) for k, v in labels.items()}])
        loss = sum(losses.values())
        if not torch.isfinite(loss):
            details = {name: float(value) for name, value in losses.items()}
            raise RuntimeError(f"Training loss is not finite at step {step + 1}: {details}")
        loss.backward()
        torch.nn.utils.clip_grad_norm_(parameters, max_norm=2.0, error_if_nonfinite=True)
        optimizer.step()
        if (step + 1) % 10 == 0:
            print(f"step={step + 1} loss={loss.item():.4f}", flush=True)
    args.output.mkdir(parents=True, exist_ok=True)
    torch.save({"classes": CLASSES, "model": model.state_dict(), "small_defects": args.small_defects,
                "backbone": args.backbone},
               args.output / "detector.pt")
    report = {"classes": CLASSES[1:], "steps": args.steps, "iou_min": .5,
              "examples": {split: len(rows) for split, rows in examples.items()},
              "small_defects": args.small_defects, "focus_training": args.focus_training,
              "backbone": args.backbone, "vary_lighting": args.vary_lighting,
              "small_target_weight": args.small_target_weight,
              "initialized_from": args.initialize_checkpoint.parent.name if args.initialize_checkpoint else None,
              "unfreeze_at": args.unfreeze_at,
              "dense_eval": args.dense_eval,
              "min_tile_support": args.min_tile_support,
              "evaluation": evaluate(model, examples["test"], device, args.cutoffs,
                                     dense=args.dense_eval, min_tile_support=args.min_tile_support)}
    (args.output / "metrics.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print({mode: {threshold: data["totals"] for threshold, data in values.items()}
           for mode, values in report["evaluation"].items()})


if __name__ == "__main__":
    main()
