"""Export labeled keyboard photos for SFT or benchmark the local NoteHealth model."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from photo_vision import KEYBOARD_PROMPT, decode_photo, inspect_keyboard


STATUSES = ("missing", "no_missing_key", "unclear")
KEYS = ("unknown", "Backspace", "Enter", "Space", "Tab", "Esc", "Shift")
EVIDENCE = ("none", "exposed_switch", "empty_socket")
SINGLE_IMAGE_PROMPT = ("Inspect the keyboard in this photograph.\nReport a missing"
                       + KEYBOARD_PROMPT.split("Report a missing", 1)[1])


def load_manifest(path):
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    splits = {}
    hashes = {}
    for row in rows:
        image_path = (path.parent / row["image"]).resolve()
        image = decode_photo(image_path.read_bytes())
        digest = hashlib.sha256()
        if image is not None:
            digest.update(str(image.size).encode())
            digest.update(image.tobytes())
        else:
            digest.update(image_path.read_bytes())
        split = row["split"]
        if split not in ("train", "val", "test"):
            raise ValueError(f"{image_path}: unknown split")
        for mapping, key in ((splits, row["laptop_id"]), (hashes, digest.hexdigest())):
            if mapping.setdefault(key, split) != split:
                raise ValueError(f"{image_path}: same laptop or image appears in different splits")
        status, key, evidence = (row["answer"][field] for field in ("status", "key", "evidence"))
        if (status not in STATUSES or key not in KEYS or evidence not in EVIDENCE
                or (status == "missing" and evidence == "none")
                or (status != "missing" and (key != "unknown" or evidence != "none"))):
            raise ValueError(f"{image_path}: invalid keyboard annotation")
        yield row, image_path, image


def export_swift(samples, destination):
    training = [row for row, _, _ in samples if row["split"] == "train"]
    if not training:
        raise ValueError("No training examples in manifest")
    if {row["answer"]["status"] for row in training} != set(STATUSES):
        raise ValueError("Training split needs examples of each status")
    if not any(row["split"] == "val" for row, _, _ in samples):
        raise ValueError("Add a validation split before exporting")
    for row, path, _ in samples:
        if row["split"] in ("train", "val") and not row.get("training_basis"):
            raise ValueError(f"{path}: document your basis for using this image in training")
    destination.mkdir(parents=True, exist_ok=True)
    for split in ("train", "val"):
        with (destination / f"{split}.jsonl").open("w", encoding="utf-8") as file:
            for row, path, _ in samples:
                if row["split"] != split:
                    continue
                sample = {"messages": [
                    {"role": "system", "content": SINGLE_IMAGE_PROMPT},
                    {"role": "user", "content": "<image>Inspect the keyboard for a missing keycap."},
                    {"role": "assistant", "content": json.dumps(row["answer"], ensure_ascii=False)},
                ], "images": [str(path)]}
                file.write(json.dumps(sample, ensure_ascii=False) + "\n")


def evaluate(samples):
    records = []
    totals = Counter()
    for row, path, image in samples:
        if row["split"] != "test":
            continue
        expected = row["answer"]
        actual = inspect_keyboard(image) if image is not None else {
            "status": "unclear", "key": "unknown", "evidence": "none"
        }
        totals[expected["status"] + "_total"] += 1
        if expected["status"] == actual["status"]:
            totals["correct_status"] += 1
        if expected["status"] == "no_missing_key" and actual["status"] == "missing":
            totals["false_positives"] += 1
        if expected["status"] == "missing" and actual["status"] != "missing":
            totals["missed_defects"] += 1
        if actual["status"] == "unclear":
            totals["abstentions"] += 1
        if expected["status"] == "missing" and expected["key"] != "unknown":
            totals["known_key_total"] += 1
            if actual["status"] == "missing" and actual["key"] == expected["key"]:
                totals["correct_key"] += 1
        records.append({"image": path.name, "laptop_id": row["laptop_id"],
                        "source": row.get("source"), "expected": expected, "actual": actual})
    if not records:
        raise ValueError("No test examples in manifest")
    return {"model": "Qwen3-VL-2B (NoteHealth keyboard inspection)",
            "examples": len(records), "counts": dict(totals), "results": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["export-swift", "evaluate"])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    samples = list(load_manifest(args.manifest))
    if args.command == "export-swift":
        export_swift(samples, args.output)
    else:
        report = evaluate(samples)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
