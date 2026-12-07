"""Processo local de mídia. Executado separadamente, sem navegador."""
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


PROGRESSION = [(0, 4, 7), (7, 11, 14), (9, 12, 16), (5, 9, 12)]
PENTATONIC = [0, 2, 4, 7, 9, 12, 14, 16]


def envelope(seconds, decay, attack=.004):
    t = np.arange(max(1, round(seconds*RATE)))/RATE
    return t, np.minimum(1, t/attack)*np.exp(-decay*t)


def kick():
    t, env = envelope(.35, 9)
    return .5*np.sin(2*np.pi*(45*t+4.4*(1-np.exp(-25*t))))*env


def snare(seed):
    t, env = envelope(.2, 24)
    return np.random.default_rng(seed).normal(0, .1, len(t))*env+.06*np.sin(2*np.pi*190*t)*np.exp(-20*t)


def hat(seed):
    t, env = envelope(.05, 70)
    noise = np.random.default_rng(seed).normal(0, 1, len(t)+1)
    return .045*np.diff(noise)*env


def tone(frequency, seconds, decay, level, harmonic=.3):
    t, env = envelope(seconds, decay, .006)
    wave_ = np.sin(2*np.pi*frequency*t)+harmonic*np.sin(2*np.pi*2*frequency*t)*np.exp(-4*t)
    fade = np.minimum(1, (len(t)-np.arange(len(t)))/(.02*RATE))
    return level*wave_*env*fade


def pad(root, chord, seconds):
    t = np.arange(round(seconds*RATE))/RATE
    shape = np.minimum(1, t/.25)*np.minimum(1, (seconds-t)/.3)
    return sum(.035*np.sin(2*np.pi*root*2**(s/12)*t) for s in chord)*shape


def score_musical(block, cache, folder):
    """Rodada com trilha contínua: falas curtas sobre a música, chamada e resposta, refrão e transição."""
    beat = 60/block["bpm"]
    root = block["root"]
    seed = block.get("seed", 0)
    rng = np.random.default_rng(seed)
    voices, hits, cues, melody = [], [], [], set()
    pos = 0

    def span(seconds):
        n = max(4, math.ceil(seconds/beat))
        return n+(-n) % 4

    def mark(count, kind, label, step=lambda i: -1):
        for i in range(count):
            cues.append((pos+i, kind, label, step(i)))

    def say(text, at):
        data = voice_data(text, cache)
        voices.append((at, data))
        return len(data)/RATE

    if block.get("intro"):
        mark(8, "music", "Oficina de Ritmos")
        melody.update(range(pos, pos+8))
        pos += 8
    else:
        hits.extend((pos+2+i/2, "fill", .5+.12*i) for i in range(4))
        mark(4, "music", block["game"])
        pos += 4
    count = span(say(block["speech"], pos)+.25)
    mark(count, "voice", block["game"])
    pos += count
    pattern = block["beats"]
    for cycle in range(3):
        for i, kind in enumerate(pattern):
            hits.append((pos+i, kind, 1))
        for i, kind in enumerate(pattern):
            cues.append((pos+i, kind, GESTURES[kind][0], i))
        pos += 8
        if cycle == 0:
            count = span(say(block["response"], pos)+.1)
            mark(count, "voice", "Sua vez")
            pos += count
        for i, kind in enumerate(pattern):
            if cycle == 2:
                hits.append((pos+i, kind, .55))
            cues.append((pos+i, kind, "Juntos!" if cycle == 2 else "Sua vez", i))
        pos += 8
    for line, text in enumerate(block.get("song", [])):
        say(text, pos)
        melody.update(range(pos, pos+8))
        if line in (1, 2):
            gesture = block["song_beats"][line-1]
            hits.extend((pos+k, gesture, .9) for k in (4, 5, 6))
        mark(8, "song", text)
        pos += 8
    count = span(say(block["closing"], pos)+block["pause"]*.5)
    mark(count, "voice", "Muito bem")
    pos += count

    length = round(pos*beat*RATE)
    length += (-length) % (RATE//FPS)
    music = np.zeros(length+RATE)
    def place(target, sound, at):
        start = round(at*beat*RATE)
        end = min(len(target), start+len(sound))
        target[start:end] += sound[:end-start]
    note = 0
    for i in range(pos):
        chord = PROGRESSION[(i//4) % 4]
        place(music, kick() if i % 2 == 0 else snare(seed+i), i)
        place(music, hat(seed+2*i), i+.5)
        place(music, tone(root/4*2**((chord[0]+(12 if i % 4 == 3 else 0))/12), beat*.95, 3, .26), i)
        if i % 4 == 0:
            place(music, pad(root/2, chord, beat*4), i)
        if i in melody:
            for half in (0, .5):
                note = int(np.clip(note+rng.choice([-2, -1, 0, 1, 1, 2]), 0, len(PENTATONIC)-1))
                if half == 0 or rng.random() < .6:
                    place(music, tone(root*2**(PENTATONIC[note]/12), beat*.5, 5, .13, .5), i+half)
    duck = np.zeros(len(music))
    speech = np.zeros(len(music))
    for at, data in voices:
        start = round(at*beat*RATE)
        end = min(len(music), start+len(data))
        speech[start:end] += data[:end-start]
        duck[max(0, start-600):end+1500] = 1
    kernel = np.ones(900)/900
    duck = np.convolve(duck, kernel, mode="same")
    percussion = np.zeros(len(music))
    for at, kind, level in hits:
        if kind == "fill":
            place(percussion, snare(int(at*10))*level*2, at)
        elif kind != "rest":
            place(percussion, hit(kind, round(beat*RATE), root*1.5, int(at*7))*level, at)
    mix = (music*(1-.6*duck)+percussion+speech)[:length]
    peak = np.abs(mix).max()
    if peak > .92:
        mix *= .92/peak
    with wave.open(str(folder/"mix.wav"), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", ""))
        wav.writeframes((mix*32767).round().astype("<i2").tobytes())
    out = []
    edges = []
    for at, kind, label, step in cues:
        edges.append((at, kind, label, step, True))
        edges.append((at+.4, kind, label, step, False))
    total = length//(RATE//FPS)
    for n, (at, kind, label, step, pulse) in enumerate(edges):
        start = round(at*beat*FPS)
        end = round(edges[n+1][0]*beat*FPS) if n+1 < len(edges) else total
        if end > start:
            out.append({"kind": kind, "label": label, "frames": end-start, "step": step,
                        "pulse": pulse, "bar": int(at//4) % 2})
    out[-1]["frames"] += total-sum(c["frames"] for c in out)
    return out


def score(block, cache, folder):
    if block.get("style") == "musical":
        return score_musical(block, cache, folder)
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


FONTS = [os.environ.get("CORTE_FONTE", ""), "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def font_file():
    """Fonte com acentos do português; a fonte padrão do Pillow não tem "ã" nem "õ"."""
    return next((f for f in FONTS if f and Path(f).is_file()), None)


def typeface(px):
    path = font_file()
    return ImageFont.truetype(path, px) if path else ImageFont.load_default(size=px)


def art(size, block, cue, cover=False):
    w,h=size
    canvas=Image.new("RGB",size,("#172e36","#1f3c47")[cue.get("bar",0)])
    draw=ImageDraw.Draw(canvas)
    def title(text,y,px,color):
        font=typeface(px)
        while draw.textlength(text,font=font)>w*.87 and px>18:
            px-=2
            font=typeface(px)
        draw.text((w/2,y),text,font=font,anchor="mm",fill=color)
    title(block["game"],h*.16,int(min(size)*.075),"#fff7df")
    x,y=w//2,int(h*.49)
    r=int(min(size)*(.19 if cue.get("pulse") else .17))
    kind=cue["kind"]
    color=COLORS.get(kind,"#f2d59a")
    if cue.get("pulse"):
        ring=int(r*1.35)
        draw.ellipse((x-ring,y-ring,x+ring,y+ring),outline=color,width=6)
    if kind in ("music","song"):
        head=int(r*.42)
        for dx in (-r*.55,r*.45):
            cx,cy=int(x+dx),int(y+r*.55)
            draw.ellipse((cx-head,cy-int(head*.75),cx+head,cy+int(head*.75)),fill=color)
            draw.rectangle((cx+head-10,cy-int(r*1.3),cx+head,cy),fill=color)
        draw.polygon([(x-r*.55+head-10,y-r*.75),(x+r*.45+head,y-r*.95),(x+r*.45+head,y-r*.6),(x-r*.55+head-10,y-r*.4)],fill=color)
    elif kind=="tap":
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
    if not cover and cue["step"]>=0:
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
        key=[cue["kind"],cue["label"],cue["step"]]+([cue["pulse"],cue["bar"]] if "pulse" in cue else [])
        pic=folder/(name+digest(key)[:12]+".png")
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
        print("Etapa: "+("montagem" if name=="episodio" else "shorts "+name[-1]),flush=True)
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
    print("Etapa: capa",flush=True)
    caption=spec["profile"]["name"] if spec["profile"].get("format")=="narrado" else "Brincadeira de ritmo"
    art(SIZE["long"],{"game":spec["title"]},{"kind":"clap","label":caption,"step":0},True).save(destination/"capa.jpg",quality=90)
    atomic_json(destination/"manifest.json",{"outputs":output,"specHash":digest(spec),"chapters":[{k:v for k,v in b.items() if k!="folder"} for b in blocks],
        "voice":VOICE_HASH,"modelRevision":"b9110752e0ab85cfcf6fc4606b9a08df4c5c1c25",
        "credits":"Voz Cadu, dataset CC0, base rdh CC0. Trilha, melodias e percussão originais sintetizadas e ilustrações originais do Corte. Fonte: "+(Path(font_file()).stem if font_file() else "padrão do Pillow (Aileron)")+".",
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

