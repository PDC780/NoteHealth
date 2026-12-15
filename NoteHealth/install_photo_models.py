"""Install the exact NoteHealth model bundle from GitHub, including in ZIP checkouts."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import HTTPException
from pathlib import Path
import re
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / ".vision-runtime"
# Pinned to the commit that published all seven files. No Git client is required.
REVISION = "5b47fbb8915c1498cc97c90468adc02c0c75bc78"
BASE = f"https://media.githubusercontent.com/media/PDC780/NoteHealth/{REVISION}/NoteHealth/.vision-runtime"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def transfer(url, partial):
    offset = partial.stat().st_size if partial.exists() else 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    with urlopen(Request(url, headers=headers), timeout=90) as response:
        if response.status == 206:
            if not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                raise OSError("Unexpected HTTP range")
        elif response.status == 200:
            offset = 0
        else:
            raise OSError(f"Unexpected HTTP status {response.status}")
        count = offset
        length = response.headers.get("Content-Length")
        with partial.open("ab" if offset else "wb") as file:
            while chunk := response.read(1024 * 1024):
                file.write(chunk)
                count += len(chunk)
                if count // (64 << 20) != (count - len(chunk)) // (64 << 20):
                    print(f"{partial.stem} — {count // (1 << 20)} МБ", flush=True)
        if length and count - offset != int(length):
            raise OSError("Incomplete download")


def ensure_file(path, url, expected):
    if path.is_file() and digest(path) == expected:
        print(f"Проверен {path.name}", flush=True)
        return
    if path.is_file():
        with path.open("rb") as stream:
            if not stream.read(80).startswith(b"version https://git-lfs.github.com/spec/v1"):
                raise RuntimeError(f"Файл {path} изменён. Сохраните его отдельно и повторите установку.")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".part")
    print(f"Загружаю {path.name} с GitHub…", flush=True)
    for attempt in range(3):
        try:
            if not partial.exists() or digest(partial) != expected:
                transfer(url, partial)
            if digest(partial) != expected:
                partial.unlink()
                raise OSError("SHA-256 mismatch")
            partial.replace(path)
            print(f"Готов {path.name}", flush=True)
            return
        except (OSError, HTTPException) as exc:
            if getattr(exc, "code", None) == 416:
                partial.unlink(missing_ok=True)
            if attempt == 2:
                raise RuntimeError(f"Не удалось загрузить {path.name}. Повторите запуск. {exc}") from exc
            time.sleep(2 ** attempt)


def install(runtime=RUNTIME, manifest=ROOT / "photo-models.sha256"):
    entries = []
    for line in manifest.read_text(encoding="ascii").splitlines():
        expected, name = line.split("  ", 1)
        if not re.fullmatch("[a-f0-9]{64}", expected) or not re.fullmatch(
                r"[a-z0-9_-]+(?:/[a-z0-9_-]+)?\.[a-z0-9]+", name):
            raise ValueError(f"Некорректная запись в {manifest.name}")
        entries.append((runtime / name, f"{BASE}/{name}", expected))
    if len(set(entry[0] for entry in entries)) != len(entries) or len(entries) != 7:
        raise ValueError("Неполный список моделей")
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = [pool.submit(ensure_file, *entry) for entry in entries]
        for task in tasks:
            task.result()


if __name__ == "__main__":
    install()
