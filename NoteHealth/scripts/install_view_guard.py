"""Install offline view validation weights from a pinned, hash-checked CLIP export."""
from pathlib import Path
import hashlib
from tempfile import TemporaryDirectory

import requests

from build_view_vectors import build


REVISION = "6b7c523703ae26e39be4b03774966f8571c7f523"
ROOT = f"https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/{REVISION}"
FILES = {
    "tokenizer.json": "f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd",
    "onnx/text_model_quantized.onnx": "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a",
    "onnx/vision_model_quantized.onnx": "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299",
}


def install(directory):
    directory.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=directory) as tmp:
        source = Path(tmp)
        for name, expected in FILES.items():
            checksum = hashlib.sha256()
            with requests.get(f"{ROOT}/{name}", stream=True, timeout=90) as response:
                response.raise_for_status()
                with (source / Path(name).name).open("wb") as file:
                    for block in response.iter_content(512 * 1024):
                        checksum.update(block)
                        file.write(block)
            if checksum.hexdigest() != expected:
                raise RuntimeError(f"Checksum mismatch for {name}")
        build(source, source / "views.npz")
        for name in ("vision_model_quantized.onnx", "views.npz"):
            (source / name).replace(directory / name)


if __name__ == "__main__":
    install(Path(__file__).resolve().parents[1] / ".vision-runtime" / "view-clip")
