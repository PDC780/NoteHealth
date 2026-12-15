"""Offline CLIP comparison of physical notebook views and unrelated pictures."""
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps


@lru_cache(maxsize=1)
def load_guard(directory):
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 3
    model = ort.InferenceSession(str(directory / "vision_model_quantized.onnx"), opts,
                                 providers=["CPUExecutionProvider"])
    with np.load(directory / "views.npz", allow_pickle=False) as data:
        return model, data["labels"], data["vectors"]


def similarities(image, directory):
    model, labels, vectors = load_guard(Path(directory))
    views = [ImageOps.fit(image, (224, 224), method=Image.Resampling.BICUBIC),
             image.resize((224, 224), Image.Resampling.BICUBIC)]
    pixels = np.asarray(views, dtype=np.float32) / 255
    pixels -= np.array([.48145466, .4578275, .40821073], dtype=np.float32)
    pixels /= np.array([.26862954, .26130258, .27577711], dtype=np.float32)
    features = model.run(["image_embeds"], {"pixel_values": pixels.transpose(0, 3, 1, 2)})[0]
    features /= np.linalg.norm(features, axis=1, keepdims=True)
    scores = vectors @ features.mean(axis=0) * 100
    return {str(k): float(scores[labels == k].max()) for k in np.unique(labels)}

# Similarity cutoffs are decision margins on the reference set, not percentages.
def matching_views(scores):
    if not all(np.isfinite(value) for value in scores.values()):
        return set()
    best = max(scores, key=scores.get)
    top = scores[best]
    if best == "unrelated" or top < 26 or top - scores["unrelated"] < 1:
        return set()
    allowed = {"other", "damage"}
    if best in {"lid", "bottom"}:
        allowed.add(best)
    if best == "open":
        allowed.update(("screen", "keyboard"))
    if best == "screen":
        allowed.add("screen")
        if scores["open"] >= top - 1.1:
            allowed.add("keyboard")
    if best == "keyboard":
        allowed.add("keyboard")
    # Macro shots of sockets, key mechanisms and connectors can look similar.
    if best in {"bottom", "ports", "detail"} and scores["ports"] >= top - 1:
        allowed.add("ports")
    if best in {"ports", "detail"} and scores["keyboard"] >= top - 1:
        allowed.add("keyboard")
    return allowed
