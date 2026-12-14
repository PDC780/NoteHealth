"""Build the fixed CLIP text vectors for offline photo validation."""
import argparse
from pathlib import Path
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

LABELS = {
    "lid": ["a closed laptop computer seen from above", "the outside top lid of a notebook computer with a logo", "back cover of a laptop display seen from behind"],
    "bottom": ["the underside of a laptop with rubber feet and screws", "the bottom cover of a laptop computer with cooling vents", "bottom view of a black laptop with white labels and a battery compartment", "the base of a laptop flipped upside down"],
    "open": ["an open laptop computer with a visible keyboard and display", "a notebook PC open on a desk"],
    "keyboard": ["close up of a laptop keyboard", "a photograph of keyboard keys with a missing keycap", "a closeup of backlit keys on a laptop"],
    "screen": ["a photo of a laptop display with a bezel", "a laptop with a cracked LCD screen"],
    "ports": ["a close up of connectors on the side of a laptop", "USB ports and jacks along a notebook computer edge"],
    "detail": ["a broken laptop hinge", "damage to the case of a laptop computer", "a laptop touchpad and palm rest"],
    "unrelated": ["a photo of a person", "a selfie", "an animal", "a pet cat or dog", "a landscape", "a photograph of a flower", "a city street with buildings", "a car", "a picture of food", "an ordinary household object", "a smartphone", "a mobile phone with a keyboard", "a tablet computer", "a computer mouse", "a desktop computer monitor", "a book", "a notebook made of paper", "a room", "a photo of a wall", "an empty desk", "a screenshot of a website", "a screenshot of a computer desktop", "a presentation slide", "a page of text", "a computer game screenshot", "a drawing", "a cartoon", "random noise", "a blurry picture", "a close up of a texture", "a logo on a solid background", "a computer motherboard"],
}


def build(source, dest):
    tok = Tokenizer.from_file(str(source / "tokenizer.json"))
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 3
    model = ort.InferenceSession(str(source / "text_model_quantized.onnx"), opts, providers=["CPUExecutionProvider"])
    labels, vectors = [], []
    for label, prompts in LABELS.items():
        for prompt in prompts:
            ids = np.array([tok.encode(prompt).ids], dtype=np.int64)
            vector = model.run(["text_embeds"], {"input_ids": ids})[0][0]
            labels.append(label)
            vectors.append(vector / np.linalg.norm(vector))
    np.savez(dest, labels=labels, vectors=vectors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    build(**vars(parser.parse_args()))
