"""Fit a language-attention QLoRA adapter on authorized, grouped image examples."""

import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from photo_vision import DEFECTS, GRADES, KEYBOARD_PROMPT, PARTS, SYSTEM_PROMPT, UNCERTAIN


KEYBOARD_INSTRUCTION = (
    "Inspect the keyboard in this photograph.\nReport a missing"
    + KEYBOARD_PROMPT.split("Report a missing", 1)[1]
)
HOUSING_INSTRUCTION = SYSTEM_PROMPT + (
    "\nFor this task, assess only the housing, edge, hinge and palm-rest surfaces. "
    "Exclude defects on the display and individual keys from defects and grade."
)
EXTERIOR_INSTRUCTION = SYSTEM_PROMPT + (
    "\nInspect each visible exterior zone separately: housing, screen, keyboard, hinges, and ports. "
    "A crack is a visible line through the material, not glare or a seam. A dent is a local depression. "
    "A chip is visibly missing material from an edge. A scuff is rubbed or worn surface coating. "
    "Look at the housing as well as the display when both are in frame."
)
HOUSING_PARTS = set(PARTS) - {"screen", "keyboard", "port"}
HOUSING_DEFECTS = set(DEFECTS) - {"missing_key", "damaged_port"}


def load_examples(manifest):
    examples = {"train": [], "val": [], "test": []}
    groups = {}
    hashes = {}
    for row in json.loads(manifest.read_text(encoding="utf-8-sig")):
        split, task, answer = row["split"], row["task"], row["answer"]
        if split not in examples or task not in ("keyboard", "housing", "exterior"):
            raise ValueError(f"Unknown split or task in {row}")
        if split != "test" and not row.get("training_basis"):
            raise ValueError(f"Missing training basis for {row['image']}")
        path = (manifest.parent / row["image"]).resolve()
        with Image.open(path) as raw:
            image = ImageOps.exif_transpose(raw).convert("RGB")
        overview = image.copy()
        overview.thumbnail((560, 560))
        fingerprint = (overview.size, hashlib.sha256(overview.tobytes()).digest())
        for locations, key in ((groups, row["laptop_id"]), (hashes, fingerprint)):
            if locations.setdefault(key, split) != split:
                raise ValueError(f"Same laptop or pixels in distinct splits: {path}")
        if task == "keyboard":
            validate_keyboard(answer)
        else:
            validate_exterior(task, answer)
        region = row.get("region")
        if region is not None:
            if (not isinstance(region, list) or len(region) != 4
                    or any(type(value) not in (int, float) for value in region)
                    or not (0 <= region[0] < region[2] <= 1 and 0 <= region[1] < region[3] <= 1)):
                raise ValueError(f"Invalid normalized crop: {path}")
            width, height = image.size
            box = tuple(round(value * side) for value, side in zip(region, (width, height) * 2))
            if min(box[2] - box[0], box[3] - box[1]) < 32:
                raise ValueError(f"Region too small: {path}")
            image = image.crop(box)
            image.thumbnail((560, 560))
        else:
            image = overview
        examples[split].append((task, image, answer, row.get("case", row["laptop_id"])))
    return examples


def validate_keyboard(answer):
    if answer["status"] not in ("missing", "no_missing_key", "unclear"):
        raise ValueError("Invalid keyboard status")
    if answer["key"] not in ("unknown", "Backspace", "Enter", "Space", "Tab", "Esc", "Shift"):
        raise ValueError("Invalid key")
    if answer["status"] == "missing":
        if answer["evidence"] not in ("exposed_switch", "empty_socket"):
            raise ValueError("Missing key requires visible evidence")
    elif answer["evidence"] != "none" or answer["key"] != "unknown":
        raise ValueError("Only missing keys can have a named key or evidence")


def validate_exterior(task, answer):
    if answer["grade"] not in set(GRADES) | UNCERTAIN:
        raise ValueError("Invalid grade")
    if answer["defects"] and answer["grade"] in UNCERTAIN | {"no_clear_wear"}:
        raise ValueError("Defects require an assessable grade below 5")
    kinds = HOUSING_DEFECTS if task == "housing" else DEFECTS
    parts = HOUSING_PARTS if task == "housing" else PARTS
    for defect in answer["defects"]:
        if defect["kind"] not in kinds or defect["part"] not in parts or defect["photo"] != 1:
            raise ValueError("Invalid one-photo defect annotation")


def encode_prompt(sample):
    task, image, _, _ = sample
    keyboard = task == "keyboard"
    instruction, request = {
        "keyboard": (KEYBOARD_INSTRUCTION, "Inspect the keyboard for a missing keycap."),
        "housing": (HOUSING_INSTRUCTION, "Photo 1: assess the visible laptop housing and report clear defects."),
        "exterior": (EXTERIOR_INSTRUCTION, "Photo 1: report all clear exterior defects by part."),
    }[task]
    return [
        {"role": "system", "content": [{"type": "text", "text": instruction}]},
        {"role": "user", "content": [{"type": "text", "text": request},
                                     {"type": "image", "image": image}]},
    ]


def encode(processor, sample):
    messages = encode_prompt(sample)
    answer = sample[2]
    prefix = processor.apply_chat_template(messages, tokenize=True, add_generation_prompt=True,
                                           return_dict=True, return_tensors="pt")
    messages.append({"role": "assistant", "content": [
        {"type": "text", "text": json.dumps(answer, separators=(",", ":"), ensure_ascii=False)}
    ]})
    batch = processor.apply_chat_template(messages, tokenize=True, add_generation_prompt=False,
                                          return_dict=True, return_tensors="pt")
    prefix_length = prefix["input_ids"].shape[-1]
    if not batch["input_ids"][0, :prefix_length].equal(prefix["input_ids"][0]):
        raise RuntimeError("Chat template did not match the assistant boundary")
    batch["labels"] = batch["input_ids"].clone()
    batch["labels"][:, :prefix_length] = -100
    batch.pop("token_type_ids", None)
    return batch


def train(args, examples):
    import torch
    from lmformatenforcer.integrations.transformers import build_token_enforcer_tokenizer_data
    from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
    from transformers import AutoProcessor, BitsAndBytesConfig, Qwen3VLForConditionalGeneration

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable in the training environment")
    torch.manual_seed(42)
    processor = AutoProcessor.from_pretrained(args.model)
    tokenizer_data = build_token_enforcer_tokenizer_data(processor.tokenizer)
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    quantization = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                     bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)
    model = Qwen3VLForConditionalGeneration.from_pretrained(
        args.model, quantization_config=quantization, dtype=dtype,
        device_map={"": 0}, attn_implementation="sdpa"
    )
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(
        model, use_gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False}
    )
    if args.adapter:
        model = PeftModel.from_pretrained(model, args.adapter, is_trainable=True)
    else:
        model = get_peft_model(model, LoraConfig(
            r=8, lora_alpha=16, target_modules=(
                r".*language_model\.layers\.\d+\.self_attn\.[qvo]_proj"
                r"|.*visual\.merger\.linear_fc[12]"
            ),
            task_type="CAUSAL_LM",
        ))
    optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=args.learning_rate)
    metrics = {"starting_point": "previous_adapter" if args.adapter else "base_model",
               "steps": args.steps, "learning_rate": args.learning_rate,
               "examples": {split: len(rows) for split, rows in examples.items()}}
    metrics["initial_loss"] = evaluate_loss(model, processor, examples)
    metrics["initial_test"] = evaluate_predictions(model, processor, examples["test"], tokenizer_data)
    model.train()
    rng = random.Random(42)
    training = examples["train"].copy()
    for step in range(args.steps):
        position = step % len(training)
        if position == 0:
            rng.shuffle(training)
        batch = encode(processor, training[position])
        optimizer.zero_grad(set_to_none=True)
        loss = response_loss(model, batch.to("cuda"))
        if not torch.isfinite(loss):
            raise RuntimeError("Non-finite training loss")
        loss.backward()
        optimizer.step()
        print(f"step={step + 1} loss={loss.item():.4f}", flush=True)
    model.save_pretrained(args.output)
    processor.save_pretrained(args.output)
    metrics["adapter_loss"] = evaluate_loss(model, processor, examples)
    metrics["adapter_test"] = evaluate_predictions(model, processor, examples["test"], tokenizer_data)
    (args.output / "pilot-metrics.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8"
    )
    print(metrics, flush=True)


def evaluate_loss(model, processor, examples):
    import torch

    model.eval()
    result = {}
    with torch.inference_mode():
        for split in ("val", "test"):
            losses = []
            for sample in examples[split]:
                batch = encode(processor, sample).to("cuda")
                loss = response_loss(model, batch)
                if not torch.isfinite(loss):
                    raise RuntimeError(f"Non-finite {split} loss")
                losses.append(loss.item())
            result[split] = sum(losses) / len(losses)
    return result


def response_loss(model, batch):
    import torch.nn.functional as functional

    labels = batch.pop("labels")
    target_length = int((labels[0] != -100).sum().item())
    if not 0 < target_length < labels.shape[-1]:
        raise RuntimeError("Invalid assistant target length")
    logits = model(**batch, use_cache=False, logits_to_keep=target_length + 1).logits
    vocabulary = logits.shape[-1]
    return functional.cross_entropy(logits[:, :-1].float().reshape(-1, vocabulary),
                                    labels[:, -target_length:].reshape(-1))


def evaluate_predictions(model, processor, samples, tokenizer_data):
    import torch
    from lmformatenforcer import JsonSchemaParser
    from lmformatenforcer.integrations.transformers import build_transformers_prefix_allowed_tokens_fn

    model.eval()
    predictions = []
    with torch.inference_mode():
        for sample in samples:
            batch = processor.apply_chat_template(
                encode_prompt(sample), tokenize=True, add_generation_prompt=True,
                return_dict=True, return_tensors="pt"
            ).to("cuda")
            batch.pop("token_type_ids", None)
            allowed = build_transformers_prefix_allowed_tokens_fn(
                tokenizer_data, JsonSchemaParser(prediction_schema(sample[0]))
            )
            tokens = model.generate(**batch, max_new_tokens=160, do_sample=False,
                                    use_cache=True, prefix_allowed_tokens_fn=allowed)
            raw = processor.decode(tokens[0, batch["input_ids"].shape[-1]:],
                                   skip_special_tokens=True)
            try:
                predicted = json.loads(raw)
            except json.JSONDecodeError:
                predicted = None
            predictions.append({"task": sample[0], "case": sample[3], "expected": sample[2], "predicted": predicted,
                                "exact_match": predicted == sample[2]})
    return predictions


def prediction_schema(task):
    def enum(values):
        return {"type": "string", "enum": sorted(values)}

    def record(fields):
        return {"type": "object", "properties": fields, "required": list(fields),
                "additionalProperties": False}

    if task == "keyboard":
        return record({
            "status": enum(("missing", "no_missing_key", "unclear")),
            "key": enum(("unknown", "Backspace", "Enter", "Space", "Tab", "Esc", "Shift")),
            "evidence": enum(("none", "exposed_switch", "empty_socket")),
        })
    kinds = HOUSING_DEFECTS if task == "housing" else DEFECTS
    parts = HOUSING_PARTS if task == "housing" else PARTS
    return record({
        "grade": enum(set(GRADES) | UNCERTAIN),
        "defects": {"type": "array", "maxItems": 3, "items": record({
            "kind": enum(kinds), "part": enum(parts), "photo": {"type": "integer", "enum": [1]},
        })},
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--model", default="Qwen/Qwen3-VL-2B-Instruct")
    parser.add_argument("--output", type=Path, default=Path("keyboard-housing-lora"))
    parser.add_argument("--adapter", type=Path, help="Continue from an existing PEFT adapter")
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--learning-rate", type=float, default=5e-5)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    examples = load_examples(args.manifest)
    print({split: len(rows) for split, rows in examples.items()}, flush=True)
    if args.validate_only:
        return
    if args.steps < 1 or not 0 < args.learning_rate < 1 or not all(examples.values()):
        parser.error("Training requires positive steps, learning rate between 0 and 1, and all three splits")
    train(args, examples)


if __name__ == "__main__":
    main()
