"""Run llama.cpp and the two application servers in one session."""
import os
import subprocess
import sys
import time
import requests
import launch
from setup_vision import root


def main():
    session = requests.Session()
    session.trust_env = False
    process = None
    try:
        launch.check_ports()
        launch.check_ports((18767,))
        with (root / "server.log").open("wb") as log:
            process = subprocess.Popen([
                str(root / "llama/llama-server.exe"), "--host", "127.0.0.1",
                "--port", "18767", "--alias", "notehealth-vision",
                "-m", str(root / "model.gguf"), "--mmproj", str(root / "vision.gguf"),
                "-c", "8192", "-np", "1", "--no-webui"
            ], stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
            deadline = time.monotonic()+120
            while process.poll() is None and time.monotonic()<deadline:
                try:
                    if session.get("http://127.0.0.1:18767/health",timeout=2).ok:
                        os.environ["NOTEHEALTH_VISION"]="1"
                        print("NoteHealth Vision ready",flush=True)
                        return launch.main()
                except requests.RequestException:
                    pass
                time.sleep(.5)
            print("Model unavailable. See .vision-runtime/server.log")
            return 1
    except KeyboardInterrupt:
        return 0
    finally:
        if process is not None:
            launch.stop_owned([process])


if __name__=="__main__":
    sys.exit(main())
