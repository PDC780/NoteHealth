"""Install dependencies and run the local photo service from a Windows ZIP checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler
import webbrowser
import zipfile

from install_photo_models import ROOT, RUNTIME, install
from launch import check_ports, stop_owned, wait_ready

URL = "http://127.0.0.1:8000/valuation#exterior"
SERVER = RUNTIME / "llama" / "llama-server.exe"
PYTHON = Path(sys.executable)
UV = RUNTIME / "tools" / "uv.exe"


def prepare():
    deps = ("requirements-photo.txt", "requirements-view.txt", "requirements.txt", "wifi.txt")
    signature = hashlib.sha256(b"".join((ROOT / f).read_bytes() for f in deps)).hexdigest()
    marker = Path(sys.prefix) / "photo-requirements.sha256"
    if not marker.exists() or marker.read_text(encoding="ascii").strip() != signature:
        subprocess.run([UV, "pip", "install", "--python", PYTHON, "-r", ROOT / deps[0]], check=True)
        marker.write_text(signature, encoding="ascii")
    install()
    with zipfile.ZipFile(RUNTIME / "llama.zip") as archive:
        for entry in archive.infolist():
            dest = SERVER.parent / entry.filename
            if not dest.is_file() or dest.stat().st_size != entry.file_size:
                archive.extract(entry, SERVER.parent)
    if not SERVER.is_file():
        raise RuntimeError("В архиве отсутствует llama-server.exe.")


def start_model(processes):
    local = build_opener(ProxyHandler({}))
    log = RUNTIME / "photo-server.log"
    with log.open("wb") as stream:
        process = subprocess.Popen([
            SERVER, "--host", "127.0.0.1", "--port", "18767", "--alias", "notehealth-vision",
            "-m", RUNTIME / "model.gguf", "--mmproj", RUNTIME / "vision.gguf",
            "-c", "8192", "-np", "1", "--no-webui"
        ], stdout=stream, stderr=stream, creationflags=subprocess.CREATE_NO_WINDOW)
    processes.append(process)
    deadline = time.monotonic() + 120
    while process.poll() is None and time.monotonic() < deadline:
        try:
            with local.open("http://127.0.0.1:18767/health", timeout=2) as reply:
                if json.load(reply).get("status") == "ok":
                    return
        except (OSError, ValueError):
            pass
        time.sleep(.5)
    raise RuntimeError(f"Модель не запустилась. Подробности в {log}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-Check", "--check", action="store_true", dest="check")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if sys.prefix == sys.base_prefix:
        raise RuntimeError("Запустите Start-NoteHealth-AI.cmd из папки проекта.")
    os.chdir(ROOT)
    os.environ.update(OMP_NUM_THREADS="3", NOTEHEALTH_VISION="1",
                      NOTEHEALTH_KEY_VERIFIER=str(RUNTIME / "key-v7"))
    prepare()
    if args.check:
        import app
        import key_verifier
        import view_guard
        import uvicorn
        view_guard.load_guard(RUNTIME / "view-clip")
        key_verifier._load(str(RUNTIME / "key-v7"))
        subprocess.run([SERVER, "--version"], check=True)
        print("Проверены файлы Qwen, CLIP, детектор и классификатор клавиатуры.")
        return
    check_ports((8000, 18767))
    processes = []
    try:
        start_model(processes)
        command = [PYTHON, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "8000"]
        if (ROOT / ".env").exists():
            command.extend(["--env-file", str(ROOT / ".env")])
        processes.append(subprocess.Popen(command))
        wait_ready(processes, ports=(8000, 18767), timeout=90)
        print(f"NoteHealth готов. {URL}\nДля остановки нажмите Ctrl+C.")
        if not args.no_browser:
            webbrowser.open(URL)
        while all(p.poll() is None for p in processes):
            time.sleep(.5)
        raise RuntimeError("Один из серверов NoteHealth остановился.")
    finally:
        stop_owned(processes)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
