"""Prepara o ambiente Python isolado, a voz e os binários de mídia do Corte."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import venv
import zipfile

from weekly import fingerprint

ROOT = Path(__file__).resolve().parent
REV = "b9110752e0ab85cfcf6fc4606b9a08df4c5c1c25"
BASE = f"https://huggingface.co/rhasspy/piper-voices/resolve/{REV}/pt/pt_BR/cadu/medium/"
MODEL = "pt_BR-cadu-medium.onnx"
FILES = {MODEL:"d5a662e3f606d5a49dd29ba9ce90c304ae45dd9543f8b0c773bcb0de282499de",
         MODEL+".json":"28c27ae86debf5e304176c5be533bbb3a483e456f42272eeB7dbfede48dae741".lower(),
         "MODEL_CARD":None}


def download(url, path, expected):
    if path.exists() and (not expected or fingerprint(path)==expected):
        return
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        part=Path(temp.name)
    try:
        with urllib.request.urlopen(url,timeout=90) as response,part.open("wb") as target:
            shutil.copyfileobj(response,target)
        if expected and fingerprint(part)!=expected:
            raise RuntimeError("O arquivo baixado diverge do hash esperado: "+path.name)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


def main():
    runtime=Path(os.environ.get("CORTE_RUNTIME",ROOT/"dados/runtime"))
    runtime.parent.mkdir(exist_ok=True,parents=True)
    venv.EnvBuilder(with_pip=True).create(runtime)
    python=runtime/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    subprocess.run([str(python),"-m","pip","install","piper-tts==1.9.0","numpy==2.5.5","Pillow==13.0.0"],check=True)
    voice=runtime/"voice"
    voice.mkdir(exist_ok=True)
    for name,expected in FILES.items():
        download(BASE+name,voice/name,expected)
    (voice/"REVISION").write_text(REV+"\n",encoding="ascii")
    if all(shutil.which(name) or os.environ.get("CORTE_"+name.upper()) for name in ("ffmpeg","ffprobe")):
        return
    if os.name!="nt":
        raise SystemExit("Instale ffmpeg e ffprobe do sistema. No Ubuntu, use sudo apt install ffmpeg.")
    target=ROOT/"dados/ferramentas"
    target.mkdir(exist_ok=True,parents=True)
    archive=target/"ffmpeg-essentials.zip"
    download("https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.1-essentials_build.zip",archive,
             "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd")
    with zipfile.ZipFile(archive) as bundle:
        for name in ("ffmpeg.exe","ffprobe.exe"):
            relative="ffmpeg-9.1-essentials_build/bin/"+name
            with bundle.open(relative) as source:
                path=target/relative
                path.parent.mkdir(exist_ok=True,parents=True)
                if not path.exists():
                    with path.open("wb") as dest:
                        shutil.copyfileobj(source,dest)


if __name__=="__main__":
    main()

