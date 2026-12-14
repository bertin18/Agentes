"""Processo local de mídia. Executado separadamente, sem navegador."""
import difflib
import hashlib
import io
import json
import math
import os
from pathlib import Path
import shutil
import re
import subprocess
import sys
import unicodedata
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from piper_tts import PiperVoice, SynthesisConfig
from episode import GESTURES, digest
import cenas

ROOT = Path(__file__).resolve().parent
RUNTIME = Path(os.environ.get("CORTE_RUNTIME", ROOT / "dados" / "runtime"))
VOICE_HASH = "d5a662e3f606d5a49dd29ba9ce90c304ae45dd9543f8b0c773bcb0de282499de"
FPS = 10
RATE = 22050
COLORS = {"clap":"#e8ae49","tap":"#68bdb0","foot":"#bc9ddb","rest":"#9cb7ca"}
SIZE = {"long":(1280,720),"short":(720,1280)}
VOICE = None
# Ajustes do pacote (spec["voz"] e spec["personagem"]); os padrões mantêm a voz e as telas originais.
TONE = 0.0
SPEED = 1.0
MASCOT = None
NAMES = {"clap": "palma", "foot": "pé", "tap": "joelho"}


def configure(spec):
    """Lê voz e personagem do roteiro. Tom em semitons (0 a 7) e velocidade de 0,8 a 1,3."""
    global TONE, SPEED, MASCOT
    voz = spec.get("voz") or {}
    TONE = float(min(7, max(0, voz.get("tom", 0))))
    SPEED = float(min(1.3, max(.8, voz.get("velocidade", 1))))
    MASCOT = spec.get("personagem") or None
    return [TONE, SPEED, MASCOT] if (TONE or SPEED != 1 or MASCOT) else None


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


def voice_key(text):
    return digest([VOICE_HASH, text] + ([TONE, SPEED] if TONE or SPEED != 1 else []))


def voice_data(text, cache):
    global VOICE
    key = voice_key(text)
    file = cache / (key+".wav")
    if not file.exists():
        if VOICE is None:
            model = RUNTIME/"voice/pt_BR-cadu-medium.onnx"
            if filehash(model) != VOICE_HASH:
                raise RuntimeError("Modelo de voz diferente da revisão selecionada.")
            VOICE = PiperVoice.load(model)
        tmp = file.with_suffix(".part")
        ratio = 2**(TONE/12)
        config = SynthesisConfig(length_scale=ratio/SPEED) if TONE or SPEED != 1 else None
        with wave.open(str(tmp),"wb") as wav:
            VOICE.synthesize_wav(text,wav,syn_config=config)
        if TONE:
            # voz mais aguda e leve: sintetiza mais lenta e reamostra, mantendo a duração e subindo o tom
            with wave.open(str(tmp),"rb") as wav:
                raw = np.frombuffer(wav.readframes(wav.getnframes()),dtype="<i2").astype(np.float32)
            shifted = np.interp(np.arange(0, len(raw)-1, ratio), np.arange(len(raw)), raw)
            with wave.open(str(tmp),"wb") as wav:
                wav.setparams((1, 2, RATE, 0, "NONE", ""))
                wav.writeframes(np.clip(shifted, -32768, 32767).round().astype("<i2").tobytes())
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
        voices.append((at, data, text))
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
    guide = float(min(.6, max(0, block.get("guia", 0))))
    for cycle in range(3):
        for i, kind in enumerate(pattern):
            hits.append((pos+i, kind, 1))
            if cycle == 0 and block.get("nomes") and kind != "rest":
                say(NAMES[kind], pos+i)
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
            elif guide:
                hits.append((pos+i, kind, guide))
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
    for at, data, _ in voices:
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
    subtitles(folder, [(at*beat, at*beat+len(data)/RATE, text) for at, data, text in voices])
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


def subtitles(folder, spoken):
    atomic_json(folder/"subs.json", [[round(a, 3), round(b, 3), t] for a, b, t in spoken])


def stamp(seconds):
    ms = round(seconds*1000)
    return f"{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}"


def write_srt(path, lines):
    """Legenda SRT das falas e versos, com o tempo de cada voz no vídeo."""
    text = "".join(f"{i}\n{stamp(a)} --> {stamp(max(b, a+1.2))}\n{t}\n\n" for i, (a, b, t) in enumerate(lines, 1))
    path.write_text(text, encoding="utf8")


def words(text):
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", text)


# Chave do cache das cenas: muda sozinha quando o desenho (cenas.py) ou a montagem mudam, para o Corte não
# reaproveitar vídeos feitos com o visual antigo.
ANIMATION = "media-v2-" + hashlib.sha256((Path(cenas.__file__).read_bytes() + Path(__file__).read_bytes())).hexdigest()[:12]


def scenes_of(block):
    """Cenas animadas da pergunta, se as falas das cenas formam exatamente a fala do bloco.
    Uma fala editada depois (sem refazer as cenas) volta para a tela simples da pergunta."""
    scenes = block.get("scenes") or []
    if block.get("type") != "narrado" or not scenes:
        return None
    joined = " ".join(" ".join(str(sc.get("speech", "")).split()) for sc in scenes)
    if joined != " ".join(block["speech"].split()):
        return None
    return cenas.normalize(scenes)


def spoken_texts(spec):
    texts = []
    for block in spec["blocks"]:
        scenes = scenes_of(block)
        if scenes:
            texts += [sc["speech"] for sc in scenes]
        texts += [block.get("speech", "") if not scenes else "", block.get("response", ""), block.get("closing", ""), *block.get("song", [])]
    return list(dict.fromkeys(t for t in texts if t and t.strip()))


def pronunciation(spec, cache):
    """Transcreve cada fala sintetizada (sem a música) e compara com o roteiro.

    Usa o faster-whisper, se estiver instalado no ambiente de mídia; sem ele, devolve None e o selo não aparece."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    store = cache/"pronuncia.json"
    known = json.loads(store.read_text(encoding="utf8")) if store.exists() else {}
    model = None
    checked, flagged = 0, []
    for text in spoken_texts(spec):
        key = voice_key(text)
        file = cache/(key+".wav")
        if not file.exists():
            continue
        if key not in known:
            if model is None:
                model = WhisperModel(os.environ.get("CORTE_WHISPER", "base"), device="cpu", compute_type="int8",
                                     download_root=str(RUNTIME/"whisper"))
            with wave.open(str(file), "rb") as wav:
                raw = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32)/32768
            # o Whisper espera 16 kHz; a voz sai em 22 050 Hz
            audio = np.interp(np.arange(0, len(raw), RATE/16000), np.arange(len(raw)), raw).astype(np.float32)
            segments, _ = model.transcribe(audio, language="pt", beam_size=1, condition_on_previous_text=False)
            known[key] = " ".join(s.text.strip() for s in segments)
        heard = known[key]
        expected, got = words(text), words(heard)
        # compara letra a letra sem espaços: o reconhecedor às vezes junta palavras ("pé no chão" -> "penochão")
        ratio = difflib.SequenceMatcher(None, "".join(expected), "".join(got)).ratio()
        checked += 1
        if ratio < .7:
            flagged.append({"text": text, "heard": heard, "score": round(ratio, 2)})
    atomic_json(store, known)
    if not checked:
        return None
    return {"ok": not flagged, "checked": checked, "flagged": flagged[:30],
            "summary": f"{checked-len(flagged)} de {checked} falas reconhecidas como escritas"}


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
    spoken=[]
    def speak(label, text):
        start=sum(c["frames"] for c in cues)/FPS
        data=voice_data(text,cache)
        add("voice",label,data)
        spoken.append((start,start+len(data)/RATE,text))
    scenes=scenes_of(block)
    if scenes:
        for n,sc in enumerate(scenes):
            start=sum(c["frames"] for c in cues)/FPS
            data=voice_data(sc["speech"],cache)
            add("voice",block["game"],data)
            cues[-1].update(scene=n,text=sc["speech"])
            spoken.append((start,start+len(data)/RATE,sc["speech"]))
            if n<len(scenes)-1:
                add("rest",block["game"],silence(.18))
                cues[-1]["scene"]=n
    else:
        speak(block["game"],block["speech"])
    if block.get("type")=="narrado":
        add("rest",block["game"],silence(block["pause"]))
        if scenes:
            cues[-1]["scene"]=len(scenes)-1
        subtitles(folder,spoken)
        with wave.open(str(folder/"mix.wav"),"wb") as wav:
            wav.setparams((1,2,RATE,0,"NONE",""))
            wav.writeframes((np.concatenate(audio)*32767).round().astype("<i2").tobytes())
        return cues
    beat=60/block["bpm"]
    for cycle in range(2):
        for i,kind in enumerate(block["beats"]):
            add(kind,GESTURES[kind][0],hit(kind,round(beat*RATE),block["root"]*(1,1.25,1.5,1.25)[i%4],i+cycle),i)
        speak("Sua vez",block["response"])
        add("rest","Experimente o ritmo",silence(block["pause"]))
        for i,kind in enumerate(block["beats"]):
            add(kind,"Sua vez",silence(beat),i)
    speak("Muito bem",block["closing"])
    subtitles(folder,spoken)
    mix=np.concatenate(audio)
    with wave.open(str(folder/"mix.wav"),"wb") as wav:
        wav.setparams((1,2,RATE,0,"NONE",""))
        wav.writeframes((mix*32767).round().astype("<i2").tobytes())
    return cues


FONTS = [os.environ.get("CORTE_FONTE", ""), "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
# legenda das cenas: texto normal, com só a palavra-chave em negrito
REGULAR_FONTS = [os.environ.get("CORTE_FONTE_NORMAL", ""), "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]


def font_file():
    """Fonte com acentos do português; a fonte padrão do Pillow não tem "ã" nem "õ"."""
    return next((f for f in FONTS if f and Path(f).is_file()), None)


def typeface(px):
    path = font_file()
    return ImageFont.truetype(path, px) if path else ImageFont.load_default(size=px)


PILLAR_COLORS = {"Ciência":("#0f2747","#ffd166"),"Tecnologia e IA":("#1d1440","#7ae7c7"),
                 "Notícias globais":("#3a1220","#ffb38a")}


def art_explainer(size, block):
    """Tela da pergunta no canal de explicações: pilar no topo e a pergunta grande no centro."""
    w,h=size
    bg,accent=PILLAR_COLORS.get(block.get("pillar"),("#16323a","#f2d59a"))
    canvas=Image.new("RGB",size,bg)
    draw=ImageDraw.Draw(canvas)
    big=typeface(int(min(size)*.9))
    draw.text((w*.78,h*.62),"?",font=big,anchor="mm",fill=tuple(int(bg[i:i+2],16)+18 for i in (1,3,5)))
    tag=str(block.get("pillar") or "")
    if tag:
        small=typeface(int(min(size)*.045))
        tw=draw.textlength(tag.upper(),font=small)
        draw.rounded_rectangle((w*.08-14,h*.1-30,w*.08+tw+14,h*.1+30),18,fill=accent)
        draw.text((w*.08,h*.1),tag.upper(),font=small,anchor="lm",fill=bg)
    px=int(min(size)*(.085 if w<h else .075))
    width=w*.84
    while True:
        font=typeface(px)
        lines,line=[],""
        for word in block["game"].split():
            test=(line+" "+word).strip()
            if draw.textlength(test,font=font)<=width or not line:
                line=test
            else:
                lines.append(line)
                line=word
        lines.append(line)
        if len(lines)<=5 or px<=28:
            break
        px-=4
    step=px*1.25
    top=h*.46-step*(len(lines)-1)/2
    for i,text in enumerate(lines):
        draw.text((w*.08,top+i*step),text,font=font,anchor="lm",fill="#fffaf0")
    draw.rectangle((w*.08,top+len(lines)*step,w*.08+w*.18,top+len(lines)*step+10),fill=accent)
    return canvas


def art(size, block, cue, cover=False):
    if block.get("pillar") is not None and not cover:
        return art_explainer(size, block)
    w,h=size
    canvas=Image.new("RGB",size,("#172e36","#1f3c47")[cue.get("bar",0)])
    draw=ImageDraw.Draw(canvas)
    def title(text,y,px,color):
        font=typeface(px)
        while draw.textlength(text,font=font)>w*(.7 if MASCOT and not cover else .87) and px>18:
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
    if MASCOT and not cover:
        mascot(draw,w,h,cue)
    return canvas


def mascot(draw, w, h, cue):
    """Personagem do canal no canto da tela: pula na batida e abre a boca quando fala ou canta."""
    r = int(min(w, h)*.075)
    # no episódio fica embaixo à direita; no Short, à direita entre o título e a forma (longe dos pontinhos)
    x = int(w*(.87 if w > h else .86))
    y = int(h*(.8 if w > h else .28)) - (int(r*.18) if cue.get("pulse") else 0)
    color = MASCOT.get("cor") or "#ff8a65"
    draw.ellipse((x-r, y-r, x+r, y+r), fill=color)
    for side in (-1, 1):
        ex, ey = x+side*int(r*.36), y-int(r*.2)
        draw.ellipse((ex-r*.2, ey-r*.24, ex+r*.2, ey+r*.24), fill="#ffffff")
        draw.ellipse((ex-r*.09, ey-r*.06, ex+r*.09, ey+r*.14), fill="#1d1b2e")
    if cue["kind"] in ("voice", "song"):
        draw.ellipse((x-r*.26, y+r*.18, x+r*.26, y+r*.62), fill="#1d1b2e")
    else:
        draw.arc((x-r*.4, y, x+r*.4, y+r*.55), 20, 160, fill="#1d1b2e", width=max(3, r//12))
    name = str(MASCOT.get("nome") or "")[:16]
    if name:
        draw.text((x, y+r*1.38), name, font=typeface(max(16, r//2)), anchor="mm", fill="#fff7df")


COVER_STYLES = [
    {"bg":"#f4b63c","ink":"#1d1b2e","accent":"#1d1b2e","shapes":("#e8553d","#2f8f83","#5b45b5"),"layout":"right"},
    {"bg":"#1f6f78","ink":"#fffaf0","accent":"#ffd65c","shapes":("#ffd65c","#ff8a65","#c3b4f5"),"layout":"note"},
    {"bg":"#5b45b5","ink":"#fffaf0","accent":"#dbf48f","shapes":("#dbf48f","#ffb84d","#7fd6c8"),"layout":"row"},
]


def wrap(draw, text, px, width):
    """Quebra o título em até duas linhas, reduzindo a fonte se for preciso."""
    while px > 40:
        font = typeface(px)
        words, lines, line = text.split(), [], ""
        for word in words:
            test = (line+" "+word).strip()
            if draw.textlength(test, font=font) <= width or not line:
                line = test
            else:
                lines.append(line)
                line = word
        lines.append(line)
        if len(lines) <= 2 and all(draw.textlength(l, font=font) <= width for l in lines):
            return font, lines
        px -= 6
    return typeface(40), [text]


def shape(draw, kind, x, y, r, color):
    if kind == "clap":
        draw.ellipse((x-r, y-r, x+r, y+r), fill=color)
    elif kind == "foot":
        draw.polygon([(x, y-r), (x+r, y+r*.8), (x-r, y+r*.8)], fill=color)
    else:
        draw.rounded_rectangle((x-r, y-r, x+r, y+r), int(r*.3), fill=color)


def cover(spec, variant, seconds):
    """Capa 1280x720 com o título do episódio; três estilos originais para o dono escolher."""
    style = COVER_STYLES[(variant-1) % len(COVER_STYLES)]
    w, h = SIZE["long"]
    canvas = Image.new("RGB", (w, h), style["bg"])
    draw = ImageDraw.Draw(canvas)
    title = spec["title"]
    brand = spec["profile"].get("name", "")
    kinds = ("clap", "foot", "tap")
    if style["layout"] == "right":
        for i, (kind, color) in enumerate(zip(kinds, style["shapes"])):
            shape(draw, kind, int(w*.79+(i-1)*70), int(h*.30+i*150), 95-i*10, color)
        font, lines = wrap(draw, title.upper(), 118, w*.6)
        y = h*.5-len(lines)*font.size*.55
        for line in lines:
            draw.text((70, y), line, font=font, fill=style["ink"])
            y += font.size*1.08
    elif style["layout"] == "note":
        x, y, r = int(w*.78), int(h*.62), 70
        for dx in (-110, 40):
            draw.ellipse((x+dx-r, y-int(r*.75), x+dx+r, y+int(r*.75)), fill=style["accent"])
            draw.rectangle((x+dx+r-22, y-260, x+dx+r, y), fill=style["accent"])
        draw.polygon([(x-110+r-22, y-260), (x+40+r, y-300), (x+40+r, y-230), (x-110+r-22, y-190)], fill=style["accent"])
        for i, color in enumerate(style["shapes"]):
            shape(draw, kinds[i], 90+i*70, 110, 24, color)
        font, lines = wrap(draw, title, 112, w*.58)
        y = h*.52-len(lines)*font.size*.55
        for line in lines:
            draw.text((70, y), line, font=font, fill=style["ink"])
            y += font.size*1.08
    else:
        font, lines = wrap(draw, title.upper(), 120, w*.86)
        y = h*.36-len(lines)*font.size*.55
        for line in lines:
            draw.text((w/2, y), line, font=font, fill=style["ink"], anchor="mt")
            y += font.size*1.08
        for i in range(5):
            shape(draw, kinds[i % 3], int(w*(.18+i*.16)), int(h*.66), 52, style["shapes"][i % 3])
    small = typeface(34)
    draw.rounded_rectangle((44, h-92, 64+draw.textlength(brand, font=small), h-40), 14, fill=style["accent"])
    draw.text((54, h-66), brand, font=small, fill=style["bg"], anchor="lm")
    badge = f"{int(seconds//60)} min"
    bw = draw.textlength(badge, font=small)+36
    draw.rounded_rectangle((w-44-bw, 40, w-44, 92), 14, fill=style["ink"])
    draw.text((w-44-bw/2, 66), badge, font=small, fill=style["bg"], anchor="mm")
    return canvas


def animated(folder, name, block, cues, output):
    """Vídeo da pergunta contada em cenas: quadros desenhados a 24 por segundo e enviados direto ao ffmpeg."""
    scenes=scenes_of(block)
    size=SIZE[name]
    colors=PILLAR_COLORS.get(block.get("pillar"),("#16323a","#f2d59a"))
    cenas.setup(FONTS,REGULAR_FONTS)
    duration=sum(c["frames"] for c in cues)/FPS
    lines=scene_timelines(scenes,cues)
    total=round(duration*cenas.ANIM_FPS)
    proc=subprocess.Popen([binary("ffmpeg"),"-nostdin","-y","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24",
                           "-s",f"{size[0]}x{size[1]}","-r",str(cenas.ANIM_FPS),"-i","pipe:0","-an","-c:v","libx264",
                           "-threads","2","-preset","veryfast","-crf","22","-pix_fmt","yuv420p","temp.mp4"],
                          cwd=folder,stdin=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        n=0
        for f in range(total):
            now=f/cenas.ANIM_FPS
            while n<len(lines)-1 and now>=lines[n]["hi"]:
                n+=1
            image=cenas.frame(size,block,scenes[n],now,lines[n],now/duration,colors)
            proc.stdin.write(image.tobytes())
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError(proc.stderr.read().decode(errors="replace")[-1800:])
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    (folder/"temp.mp4").replace(output)
    return output


def scene_timelines(scenes, cues):
    """Início e fim de cada cena e o tempo estimado de cada palavra da fala dela."""
    at=0.
    bounds,voice={},{}
    for c in cues:
        a,b=at,at+c["frames"]/FPS
        at=b
        k=c.get("scene",0)
        lo,hi=bounds.get(k,(a,b))
        bounds[k]=(min(lo,a),max(hi,b))
        if c["kind"]=="voice" and k not in voice:
            voice[k]=(a,b-a)
    last=len(scenes)-1
    out=[]
    for k,sc in enumerate(scenes):
        lo,hi=bounds.get(k,(0.,0.))
        start,length=voice.get(k,(lo,hi-lo))
        out.append(cenas.timeline(sc,start,length,lo,hi,k==0,k==last))
    return out


def segment(folder, name, block, cues):
    output=folder/(name+"-cfr.mp4")
    if output.exists():
        return output
    if scenes_of(block):
        return animated(folder, name, block, cues, output)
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
    extra=configure(spec)
    for index,block in enumerate(spec["blocks"]):
        folder=cache/digest([block,VOICE_HASH,ANIMATION if scenes_of(block) else "media-v1"]+([extra] if extra else []))
        folder.mkdir(exist_ok=True)
        cuefile=folder/"cues.json"
        if not cuefile.exists() or not (folder/"subs.json").exists():
            atomic_json(cuefile,score(block,voice_cache,folder))
        cues=json.loads(cuefile.read_text(encoding="utf8"))
        segment(folder,"long",block,cues)
        if index in spec["cuts"]:
            segment(folder,"short",block,cues)
        seconds=sum(c["frames"] for c in cues)/FPS
        blocks.append({"folder":folder,"start":round(elapsed,2),"seconds":seconds,"game":block["game"],
                       "subs":json.loads((folder/"subs.json").read_text(encoding="utf8"))})
        elapsed+=seconds
        print(f"Bloco {index+1}/{len(spec['blocks'])}",flush=True)
    output={}
    captions={}
    for name,indices in [("episodio",list(range(len(blocks))))]+[("corte"+str(n+1),[i]) for n,i in enumerate(spec["cuts"])]:
        print("Etapa: "+("montagem" if name=="episodio" else "shorts "+name[5:]),flush=True)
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
        lines,offset=[],0.
        for i in indices:
            lines+=[(offset+a,offset+b,t) for a,b,t in blocks[i]["subs"]]
            offset+=blocks[i]["seconds"]
        write_srt(destination/(name+".srt"),lines)
        captions[name]={"file":name+".srt","sha256":filehash(destination/(name+".srt")),"lines":len(lines)}
    print("Etapa: capa",flush=True)
    covers=[]
    for n in range(1,4):
        cover(spec,n,output["episodio"]["seconds"]).save(destination/f"capa-{n}.jpg",quality=90)
        covers.append({"file":f"capa-{n}.jpg","sha256":filehash(destination/f"capa-{n}.jpg")})
    shutil.copyfile(destination/"capa-1.jpg",destination/"capa.jpg")
    print("Etapa: pronuncia",flush=True)
    try:
        speech=pronunciation(spec,voice_cache)
    except Exception as exc:
        print("Pronúncia não conferida:",str(exc)[:300],flush=True)
        speech=None
    atomic_json(destination/"manifest.json",{"outputs":output,"specHash":digest(spec),"chapters":[{k:v for k,v in b.items() if k not in ("folder","subs")} for b in blocks],"captions":captions,
        "voice":VOICE_HASH,"modelRevision":"b9110752e0ab85cfcf6fc4606b9a08df4c5c1c25",
        "credits":"Voz Cadu, dataset CC0, base rdh CC0. Trilha, melodias e percussão originais sintetizadas e ilustrações originais do Corte. Fonte: "+(Path(font_file()).stem if font_file() else "padrão do Pillow (Aileron)")+".",
        "covers":covers,"pronunciation":speech,"coverChoice":1,"coverHash":filehash(destination/"capa.jpg")})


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

