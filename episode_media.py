"""Worker local de mídia. Chamado em processo separado, sem navegador."""
import hashlib
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from piper_tts import PiperVoice
from episode import GESTURES, digest

ROOT = Path(__file__).resolve().parent
RUNTIME = Path(os.environ.get("CORTE_RUNTIME", ROOT / "dados" / "runtime"))
VOICE_HASH = "d5a662e3f606d5a49dd29ba9ce90c304ae45dd9543f8b0c773bcb0de282499de"
FPS = 10
RATE = 22050
COLORS = {"clap":"#e8ae49","tap":"#68bdb0","foot":"#bc9ddb","rest":"#9cb7ca"}
SIZE = {"long":(1280,720),"short":(720,1280)}
VOICE = None


def binary(name):
    local = sorted((ROOT / "dados" / "ferramentas").glob("*/bin/"+name+".exe"))
    path = os.environ.get("CORTE_"+name.upper()) or shutil.which(name) or (local[0] if local else None)
    if not path:
        raise RuntimeError("Instale "+name+" para montar o episódio.")
    return str(path)


def execute(name, args, cwd):
    result = subprocess.run([binary(name), *map(str,args)], cwd=cwd, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=900)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace")[-1800:])
    return result.stdout


def encode(args, cwd):
    return execute("ffmpeg", ["-nostdin","-y","-loglevel","error",*args], cwd)


def filehash(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1048576),b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False),encoding="utf8")
    tmp.replace(path)


def voice_data(text, cache):
    global VOICE
    key = digest([VOICE_HASH, text])
    file = cache / (key+".wav")
    if not file.exists():
        if VOICE is None:
            model = RUNTIME/"voice/pt_BR-cadu-medium.onnx"
            if filehash(model) != VOICE_HASH:
                raise RuntimeError("Modelo de voz diferente da revisão selecionada.")
            VOICE = PiperVoice.load(model)
        tmp = file.with_suffix(".part")
        with wave.open(str(tmp),"wb") as wav:
            VOICE.synthesize_wav(text,wav)
        tmp.replace(file)
    with wave.open(str(file),"rb") as wav:
        if wav.getframerate()!=RATE or wav.getnchannels()!=1:
            raise RuntimeError("Formato de voz inesperado.")
        return np.frombuffer(wav.readframes(wav.getnframes()),dtype="<i2").astype(np.float32)/32768*.77


def hit(kind, samples, frequency, seed):
    t = np.arange(samples)/RATE
    if kind == "rest":
        return np.zeros(samples)
    tone = np.sin(2*np.pi*frequency*t) * np.exp(-6*t)
    rng = np.random.default_rng(seed)
    if kind == "clap":
        sound = rng.normal(0,.23,samples)*np.exp(-23*t)+.12*tone
    elif kind == "foot":
        sound = .45*np.sin(2*np.pi*(88*t+.85*(1-np.exp(-20*t))))*np.exp(-13*t)
    else:
        sound = .34*tone+.1*np.sin(2*np.pi*frequency*2*t)*np.exp(-18*t)
    return np.clip(sound*np.minimum(1,t*400),-.68,.68)


def score(block, cache, folder):
    cues, audio = [], []
    frame_samples=RATE//FPS
    def add(kind, label, samples, step=-1):
        frames=max(1,math.ceil(len(samples)/frame_samples))
        audio.append(np.pad(samples,(0,frames*frame_samples-len(samples))))
        cues.append({"kind":kind,"label":label,"frames":frames,"step":step})
    def silence(seconds):
        return np.zeros(round(RATE*seconds))
    add("voice",block["game"],voice_data(block["speech"],cache))
    if block.get("type")=="narrado":
        add("rest",block["game"],silence(block["pause"]))
        with wave.open(str(folder/"mix.wav"),"wb") as wav:
            wav.setparams((1,2,RATE,0,"NONE",""))
            wav.writeframes((np.concatenate(audio)*32767).round().astype("<i2").tobytes())
        return cues
    beat=60/block["bpm"]
    for cycle in range(2):
        for i,kind in enumerate(block["beats"]):
            add(kind,GESTURES[kind][0],hit(kind,round(beat*RATE),block["root"]*(1,1.25,1.5,1.25)[i%4],i+cycle),i)
        add("voice","Sua vez",voice_data(block["response"],cache))
        add("rest","Experimente o ritmo",silence(block["pause"]))
        for i,kind in enumerate(block["beats"]):
            add(kind,"Sua vez",silence(beat),i)
    add("voice","Muito bem",voice_data(block["closing"],cache))
    mix=np.concatenate(audio)
    with wave.open(str(folder/"mix.wav"),"wb") as wav:
        wav.setparams((1,2,RATE,0,"NONE",""))
        wav.writeframes((mix*32767).round().astype("<i2").tobytes())
    return cues


def art(size, block, cue, cover=False):
    w,h=size
    canvas=Image.new("RGB",size,"#172e36")
    draw=ImageDraw.Draw(canvas)
    def title(text,y,px,color):
        font=ImageFont.load_default(size=px)
        while draw.textlength(text,font=font)>w*.87 and px>18:
            px-=2
            font=ImageFont.load_default(size=px)
        draw.text((w/2,y),text,font=font,anchor="mm",fill=color)
    title(block["game"],h*.16,int(min(size)*.075),"#fff7df")
    x,y=w//2,int(h*.49)
    r=int(min(size)*.17)
    kind=cue["kind"]
    color=COLORS.get(kind,"#f2d59a")
    if kind=="tap":
        draw.rounded_rectangle((x-r,y-r,x+r,y+r),r//4,fill=color)
    elif kind=="foot":
        draw.polygon([(x,y-r),(x+r,y+r),(x-r,y+r)],fill=color)
    elif kind=="rest":
        for dx in (-r*.33,r*.33):
            draw.rounded_rectangle((x+dx-r*.18,y-r*.7,x+dx+r*.18,y+r*.7),12,fill=color)
    else:
        draw.ellipse((x-r,y-r,x+r,y+r),fill=color)
        if kind=="clap":
            for side in (-1,1):
                for k in (-1,0,1):
                    draw.line((x+side*r*1.12,y+k*r*.34,x+side*r*1.43,y+k*r*.48),fill=color,width=7)
    title(cue["label"],h*.76,int(min(size)*.063),"#fff7df")
    if not cover:
        for i in range(8):
            xx=w*.28+i*w*.44/7
            rr=9 if i!=cue["step"] else 14
            draw.ellipse((xx-rr,h*.87-rr,xx+rr,h*.87+rr),fill=color if i==cue["step"] else "#56717a")
    return canvas


def segment(folder, name, block, cues):
    output=folder/(name+"-cfr.mp4")
    if output.exists():
        return output
    items=[]
    for cue in cues:
        pic=folder/(name+digest([cue["kind"],cue["label"],cue["step"]])[:12]+".png")
        if not pic.exists():
            art(SIZE[name],block,cue).save(pic)
        items.extend(["file '"+pic.name+"'","duration "+str(cue["frames"]/FPS)])
    items.append("file '"+pic.name+"'")
    (folder/"slides.txt").write_text("\n".join(items),encoding="ascii")
    duration=sum(c["frames"] for c in cues)/FPS
    encode(["-f","concat","-safe","1","-i","slides.txt","-vf",f"fps={FPS},tpad=stop_mode=clone:stop_duration=15",
            "-frames:v",round(duration*FPS),"-an","-c:v","libx264",
            "-threads","2","-preset","veryfast","-crf","22","-pix_fmt","yuv420p","temp.mp4"],folder)
    (folder/"temp.mp4").replace(output)
    return output


def validate(folder, file, dims, seconds):
    result=json.loads(execute("ffprobe",["-v","error","-show_streams","-show_format","-of","json",file],folder))
    video=next(s for s in result["streams"] if s["codec_type"]=="video")
    sound=next(s for s in result["streams"] if s["codec_type"]=="audio")
    length=float(result["format"]["duration"])
    if (video["width"],video["height"])!=dims or abs(length-seconds)>.35 or abs(float(sound["duration"])-float(video["duration"]))>.35:
        raise RuntimeError("Falha na verificação de duração, formato ou sincronismo.")
    raw=execute("ffmpeg",["-v","error","-i",file,"-map","0:a","-f","s16le","-ac","1","-ar","22050","pipe:1"],folder)
    samples=np.frombuffer(raw,dtype="<i2").astype(np.int32)
    peak=int(np.abs(samples).max())
    if peak<100 or peak>=32767:
        raise RuntimeError("Áudio ausente ou saturado.")
    return {"seconds":length,"width":dims[0],"height":dims[1],"peak":peak/32768,
            "sha256":filehash(folder/file)}


def render(spec, destination):
    destination.mkdir(parents=True,exist_ok=True)
    cache=destination.parent/"blocks"
    cache.mkdir(exist_ok=True)
    voice_cache=cache/"speech"
    voice_cache.mkdir(exist_ok=True)
    blocks=[]
    elapsed=0.
    for index,block in enumerate(spec["blocks"]):
        folder=cache/digest([block,VOICE_HASH,"media-v1"])
        folder.mkdir(exist_ok=True)
        cuefile=folder/"cues.json"
        if not cuefile.exists():
            atomic_json(cuefile,score(block,voice_cache,folder))
        cues=json.loads(cuefile.read_text(encoding="utf8"))
        segment(folder,"long",block,cues)
        if index in spec["cuts"]:
            segment(folder,"short",block,cues)
        seconds=sum(c["frames"] for c in cues)/FPS
        blocks.append({"folder":folder,"start":round(elapsed,2),"seconds":seconds,"game":block["game"]})
        elapsed+=seconds
        print(f"Bloco {index+1}/{len(spec['blocks'])}",flush=True)
    output={}
    for name,indices in [("episodio",list(range(len(blocks)))),("corte1",[spec["cuts"][0]]),("corte2",[spec["cuts"][1]])]:
        orientation="long" if name=="episodio" else "short"
        paths=[blocks[i]["folder"] for i in indices]
        for listing,filename in [("video",orientation+"-cfr.mp4"),("audio","mix.wav")]:
            rel=[os.path.relpath(p/filename,destination).replace(os.sep,"/") for p in paths]
            (destination/(listing+".txt")).write_text("\n".join("file '"+p+"'" for p in rel),encoding="utf8")
        file=name+".mp4"
        encode(["-f","concat","-safe","0","-i","video.txt","-f","concat","-safe","0","-i","audio.txt",
                "-map","0:v","-map","1:a","-c:v","copy","-c:a","aac","-b:a","112k","-movflags","+faststart","out.mp4"],destination)
        (destination/"out.mp4").replace(destination/file)
        duration=sum(blocks[i]["seconds"] for i in indices)
        output[name]={**validate(destination,file,SIZE[orientation],duration),"start":blocks[indices[0]]["start"],
                      "indices":indices,"file":file}
    caption=spec["profile"]["name"] if spec["profile"].get("format")=="narrado" else "Brincadeira de ritmo"
    art(SIZE["long"],{"game":spec["title"]},{"kind":"clap","label":caption,"step":0},True).save(destination/"capa.jpg",quality=90)
    atomic_json(destination/"manifest.json",{"outputs":output,"specHash":digest(spec),"chapters":[{k:v for k,v in b.items() if k!="folder"} for b in blocks],
        "voice":VOICE_HASH,"modelRevision":"b9110752e0ab85cfcf6fc4606b9a08df4c5c1c25",
        "credits":"Voz Cadu, dataset CC0, base rdh CC0. Percussão sintetizada e ilustrações originais do Corte. Fonte padrão do Pillow (Aileron).",
        "coverHash":filehash(destination/"capa.jpg")})


if __name__=="__main__":
    destination=Path(sys.argv[2])
    destination.mkdir(exist_ok=True,parents=True)
    with (destination.parent/".render.lock").open("a+b") as lock:
        if os.name=="nt":
            import msvcrt
            import time
            lock.seek(0)
            while True:
                try:
                    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                    break
                except OSError:
                    time.sleep(1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX)
        render(json.loads(Path(sys.argv[1]).read_text(encoding="utf8")),destination)

