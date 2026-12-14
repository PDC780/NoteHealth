"""Fetch the local CPU runtime and Qwen weights documented in demo/README.md."""
from pathlib import Path
import hashlib
import requests, zipfile, shutil, concurrent.futures
root = Path(__file__).resolve().parent / ".vision-runtime"
base = "https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/main/"
files = [
 ("llama.zip","https://github.com/ggml-org/llama.cpp/releases/download/b13035/llama-b13035-bin-win-cpu-x64.zip",25631157),
 ("model.gguf",base+"Qwen3VL-2B-Instruct-Q4_K_M.gguf",1107409952),
 ("vision.gguf",base+"mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf",445053216)]
hashes = {
    "llama.zip":"cd2999468f5cbf460f39f67b9570cfbe751be83161d087f8f3b24ee49836f111",
    "model.gguf":"089d75c52f4b7ffc56ba998ffc50aae89fcafc755f9e7208aacca281dca6c2ae",
    "vision.gguf":"f9a68fabba69c3b81e153367b2c7521030b0fa8bb0de400c9599c8e6725f9c82",
}

def valid(path, name, size):
    if not path.exists() or path.stat().st_size != size:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            digest.update(chunk)
    return digest.hexdigest() == hashes[name]

def fetch(item):
    name,url,size=item
    path=root/name
    if valid(path,name,size): return
    temp=root/(name+".part")
    with requests.get(url,stream=True,timeout=120) as r:
        r.raise_for_status()
        with temp.open("wb") as out:
            for n, chunk in enumerate(r.iter_content(1024*1024), 1):
                out.write(chunk)
                if n % 32 == 0:
                    print(name, n, "/", size//1048576, "MiB", flush=True)
    if not valid(temp,name,size): raise ValueError("Incomplete download: "+name)
    temp.replace(path)
    print("Ready:",name,flush=True)
if __name__=="__main__":
    root.mkdir(exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(3) as pool: list(pool.map(fetch,files))
    dest=root/"llama"
    dest.mkdir(exist_ok=True)
    with zipfile.ZipFile(root/"llama.zip") as archive:
        for entry in archive.namelist():
            if entry.endswith((".dll","llama-server.exe")):
                with archive.open(entry) as src,(dest/Path(entry).name).open("wb") as out:
                    shutil.copyfileobj(src,out)
    if not (dest/"llama-server.exe").exists(): raise ValueError("Missing llama-server")
