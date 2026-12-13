"""IA de edição: aplica o pedido do dono no roteiro do próprio pacote, sem trocar o tema.

Usa o Claude Code já conectado na assinatura do dono (modo não interativo, sem ferramentas).
O modelo devolve só as mudanças; tudo é validado aqui antes de entrar no roteiro.
"""
import copy
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import server as studio

MODEL = os.environ.get("CORTE_EDITOR_MODELO", "opus")

RULES = """Você é a IA de edição do canal infantil de brincadeiras musicais (público de 3 a 5 anos, português do Brasil).
O dono revisou o vídeo e escreveu um pedido. Aplique o pedido NESTE vídeo, mantendo o tema e os jogos, e devolva
só as mudanças em JSON. Faça mudanças concretas e generosas: se ele pede mais diversão, reescreva as falas.

O que o motor de vídeo consegue fazer hoje:
- Reescrever falas: "speech" (fala de abertura da rodada, até 350 caracteres; a primeira rodada abre o vídeo),
  "response" (chamada para a criança responder, até 60), "closing" (fala final da rodada, até 200),
  "song" (os versos do refrão, mesma quantidade de versos, até 60 cada), "game" (nome do jogo, até 40).
- Ritmo: "bpm" de 90 a 130 por rodada; "pause" de 0,5 a 3 segundos.
- Mostrar o som do que fazer: "guia" de 0 a 0,6 toca o som dos gestos baixinho enquanto a criança tenta
  (0 = silêncio, 0,35 = guia suave); "nomes": true faz a voz dizer o nome de cada gesto (palma, pé, joelho)
  junto com o som na primeira vez que o padrão toca.
- Voz: só existe uma voz sintetizada, masculina adulta (Cadu). "voz.tom" de 0 a 7 semitons deixa a voz mais
  aguda e leve, num tom de desenho animado (4 a 5 já soa bem infantil; acima de 6 fica esquisito);
  "voz.velocidade" de 0,8 a 1,3 (1 = normal). Não é uma voz de criança de verdade.
- Personagem: um mascote desenhado (círculo colorido com olhos e boca) fica no canto da tela, pula na batida e
  abre a boca quando fala ou canta. Defina "personagem": {"nome": até 16 caracteres, "cor": "#rrggbb",
  "descricao": até 200 caracteres}. As falas podem apresentá-lo e falar como ele.
- Título "title" (até 60) e resumo "novelty" (até 160) do episódio.

O que NÃO dá para fazer agora: trocar por outra voz ou voz de criança real, animação de corpo, cenários ou
imagens novas, outro estilo de trilha, novos jogos ou rodadas, mudar os gestos do padrão. Se o pedido precisar
disso, faça o mais próximo possível e explique em "nao_possivel".

Regras do canal: frases curtas e alegres, fáceis de cantar junto; nada de pedir para comentar, curtir, se
inscrever ou comprar; nada de marcas, personagens de terceiros ou músicas conhecidas.

Responda somente com um objeto JSON neste formato:
{"resumo": "uma frase dizendo o que mudou",
 "mudancas": ["lista curta e concreta do que foi alterado"],
 "nao_possivel": ["o que do pedido não deu para fazer e por quê"],
 "episodio": {"title": "...", "novelty": "...", "voz": {"tom": 4, "velocidade": 1.05},
              "personagem": {"nome": "...", "cor": "#ff8a65", "descricao": "..."}},
 "rodadas": [{"indice": 0, "speech": "...", "response": "...", "closing": "...", "song": ["..."],
              "bpm": 110, "pause": 1.1, "guia": 0.35, "nomes": true, "game": "..."}]}
Em "episodio" e em cada rodada, inclua só os campos que mudam. "indice" começa em 0."""


RULES_EXPLICA = """Você é a IA de edição do canal de explicações curtas (ciência, tecnologia e IA, e notícias globais;
público adolescente e adulto, português do Brasil). Cada rodada é uma pergunta que vira um Short narrado.
O dono revisou o vídeo e escreveu um pedido. Aplique o pedido NESTE vídeo e devolva só as mudanças em JSON.

O que o motor consegue fazer hoje:
- "speech": a fala inteira da pergunta (a primeira frase é o gancho; até 600 caracteres; para virar Short precisa
  ficar entre 25 e 45 segundos, cerca de 0,08 s por caractere).
- "game": a pergunta (até 90 caracteres). "pause": silêncio no fim, de 0,5 a 3 segundos.
- Voz: "voz.tom" de 0 a 7 semitons e "voz.velocidade" de 0,8 a 1,3 (1 = normal). Só existe a voz do Cadu.
- Título "title" (até 60) e resumo "novelty" (até 160) do episódio.

O que NÃO dá para fazer agora: outra voz, imagens geradas, vídeo de acervo, música de fundo ou novas perguntas.
Se o pedido precisar disso, faça o mais próximo possível e explique em "nao_possivel".

Regras: mantenha os fatos. Não acrescente número ou afirmação nova sem ter certeza; se o pedido pedir um dado que
você não sabe, diga em "nao_possivel". Gancho de até 12 palavras, sem "Você sabia" nem "Neste vídeo".
Unidades e números por extenso, sem siglas nem símbolos (a voz é sintética). Sem conselho médico ou financeiro.

Responda somente com um objeto JSON neste formato:
{"resumo": "uma frase dizendo o que mudou",
 "mudancas": ["lista curta e concreta do que foi alterado"],
 "nao_possivel": ["o que do pedido não deu para fazer e por quê"],
 "episodio": {"title": "...", "novelty": "...", "voz": {"tom": 0, "velocidade": 1.05}},
 "rodadas": [{"indice": 0, "speech": "...", "game": "...", "pause": 1.0}]}
Em "episodio" e em cada rodada, inclua só os campos que mudam. "indice" começa em 0."""


def explainer(spec):
    return spec.get("profile", {}).get("format") == "curiosidades"


class EditorError(Exception):
    pass


def claude_binary():
    found = os.environ.get("CORTE_CLAUDE") or shutil.which("claude")
    if not found:
        for candidate in (Path.home()/".local/bin/claude.exe", Path.home()/".local/bin/claude"):
            if candidate.is_file():
                found = str(candidate)
                break
    if not found:
        raise EditorError("O Claude Code não foi encontrado neste computador. Instale e entre com a sua conta.")
    return found


def editable(spec):
    keys = ("game", "round", "speech", "response", "closing", "song", "bpm", "pause", "guia", "nomes", "beats", "claims")
    rounds = [{"indice": i, **{k: b[k] for k in keys if k in b}} for i, b in enumerate(spec["blocks"])]
    return {"title": spec["title"], "novelty": spec.get("novelty", ""), "voz": spec.get("voz", {"tom": 0, "velocidade": 1}),
            "personagem": spec.get("personagem"), "rodadas": rounds}


EPISODE = (490, 575)   # margem dentro dos 8 a 10 minutos conferidos na checagem
SHORT = (27, 41)       # margem dentro dos 25 a 45 segundos dos Shorts
CHAR = .08             # segundos de fala por caractere, medido na voz do Cadu


def estimate(spec):
    """Duração aproximada de cada rodada musical, seguindo a mesma conta de compassos da montagem."""
    speed = (spec.get("voz") or {}).get("velocidade", 1)
    seconds = []
    if explainer(spec):
        return [round(len(b["speech"])*CHAR/speed+b.get("pause", 1), 1) for b in spec["blocks"]]
    for b in spec["blocks"]:
        if b.get("style") != "musical":
            return None
        beat = 60/b["bpm"]

        def span(s):
            n = max(4, math.ceil(s/beat))
            return n+(-n) % 4
        say = lambda t: len(t)*CHAR/speed
        pos = 8 if b.get("intro") else 4
        pos += span(say(b["speech"])+.25) + 48 + span(say(b["response"])+.1)
        pos += 8*len(b.get("song", []))
        pos += span(say(b["closing"])+b["pause"]*.5)
        seconds.append(round(pos*beat, 1))
    return seconds


def timing_problem(spec):
    per = estimate(spec)
    if per is None:
        return ""
    total = sum(per)
    if not explainer(spec) and not EPISODE[0] <= total <= EPISODE[1]:
        return f"O episódio ficaria com cerca de {round(total)} s; precisa ficar entre {EPISODE[0]} e {EPISODE[1]} s."
    for n, i in enumerate(spec.get("cuts", [])):
        if not SHORT[0] <= per[i] <= SHORT[1]:
            return f"A rodada {i} (Short {n+1}) ficaria com cerca de {round(per[i])} s; precisa ficar entre {SHORT[0]} e {SHORT[1]} s."
    return ""


def prompt(spec, request, feedback=""):
    history = [{"pedido": e["pedido"], "resumo": e.get("resumo", "")} for e in spec.get("edicoes_ia", [])][-5:]
    per = estimate(spec)
    limits = (f"as rodadas {spec.get('cuts', [])} viram Shorts e cada uma deve ficar entre {SHORT[0]} e {SHORT[1]} s; "
              f"cada caractere de fala soma cerca de {CHAR} s.") if explainer(spec) else None
    timing = {} if per is None else {
        "duracao_estimada_segundos": round(sum(per)), "segundos_por_rodada": per,
        "limites": limits or f"episódio entre {EPISODE[0]} e {EPISODE[1]} s; as rodadas {spec.get('cuts', [])} viram Shorts e cada uma "
                   f"deve ficar entre {SHORT[0]} e {SHORT[1]} s; cada caractere de fala soma cerca de {CHAR} s e um bpm "
                   "menor deixa a rodada mais longa. Se alongar umas falas, encurte outras."}
    data = {"pedido_do_dono": request, "edicoes_anteriores": history, "duracao": timing, "video_atual": editable(spec)}
    text = (RULES_EXPLICA if explainer(spec) else RULES) + "\n\nDados:\n" + json.dumps(data, ensure_ascii=False)
    if feedback:
        text += "\n\nSua resposta anterior não coube no tempo: " + feedback + " Refaça respeitando os limites."
    return text


def ask(text, keepalive=lambda: None, timeout=900):
    """Roda o Claude Code sem ferramentas e devolve o JSON da resposta."""
    with tempfile.TemporaryDirectory() as folder:
        # entrada e saída em arquivos: um pipe cheio travaria o processo no Windows
        base = Path(folder)
        (base/"pedido.txt").write_text(text, encoding="utf8")
        with (base/"pedido.txt").open("rb") as source, (base/"saida.json").open("wb") as sink, (base/"erro.txt").open("wb") as errors:
            proc = subprocess.Popen([claude_binary(), "-p", "--model", MODEL, "--output-format", "json", "--tools", "",
                                     "--no-session-persistence"], cwd=folder, stdin=source, stdout=sink, stderr=errors)
            started = time.monotonic()
            try:
                while proc.poll() is None:
                    if time.monotonic()-started > timeout:
                        raise EditorError("A IA de edição demorou demais para responder.")
                    keepalive()
                    time.sleep(2)
            except BaseException:
                proc.kill()
                proc.wait()
                raise
        out = (base/"saida.json").read_text(encoding="utf8", errors="replace")
        err = (base/"erro.txt").read_text(encoding="utf8", errors="replace")
    try:
        outer = json.loads(out)
    except ValueError:
        raise EditorError("O Claude Code não respondeu: "+(err or out).strip()[:300]) from None
    if outer.get("is_error") or proc.returncode:
        raise EditorError("O Claude Code recusou o pedido: "+str(outer.get("result") or err)[:300])
    body = str(outer.get("result", ""))
    match = re.search(r"\{.*\}", body, re.S)
    if not match:
        raise EditorError("A IA de edição não devolveu as mudanças.")
    try:
        return json.loads(match.group(0))
    except ValueError:
        raise EditorError("A resposta da IA de edição veio incompleta.") from None


def text(value, limit, label):
    """Corta o excesso no último espaço, sem deixar o campo vazio."""
    if isinstance(value, str) and len(value.strip()) > limit:
        value = value.strip()[:limit].rsplit(" ", 1)[0]
    return studio.clean(value, limit, label)


def number(value, low, high, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EditorError(label+" inválido.")
    return min(high, max(low, float(value)))


def merge(spec, answer):
    """Aplica a resposta validada. Devolve as mudanças conferidas (campos ignorados não entram)."""
    applied = []
    top = answer.get("episodio") or {}
    if not isinstance(top, dict):
        top = {}
    if top.get("title"):
        spec["title"] = text(top["title"], 60, "título")
    if top.get("novelty"):
        spec["novelty"] = text(top["novelty"], 160, "resumo")
    voz = top.get("voz")
    if isinstance(voz, dict):
        current = dict(spec.get("voz") or {"tom": 0, "velocidade": 1})
        if "tom" in voz:
            current["tom"] = round(number(voz["tom"], 0, 7, "Tom"), 1)
        if "velocidade" in voz:
            current["velocidade"] = round(number(voz["velocidade"], .8, 1.3, "Velocidade"), 2)
        spec["voz"] = current
    if "personagem" in top:
        p = top["personagem"]
        if p is None:
            spec.pop("personagem", None)
        elif isinstance(p, dict) and p.get("nome"):
            color = p.get("cor") if isinstance(p.get("cor"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", p["cor"]) else "#ff8a65"
            spec["personagem"] = {"nome": text(p["nome"], 16, "nome do personagem"), "cor": color,
                                  "descricao": text(p.get("descricao") or p["nome"], 200, "descrição do personagem")}
    rounds = answer.get("rodadas") or []
    if not isinstance(rounds, list):
        rounds = []
    for edit in rounds:
        if not isinstance(edit, dict) or type(edit.get("indice")) is not int or not 0 <= edit["indice"] < len(spec["blocks"]):
            continue
        block = spec["blocks"][edit["indice"]]
        musical = block.get("style") == "musical"
        if edit.get("speech"):
            block["speech"] = text(edit["speech"], 350 if block.get("type") != "narrado" else 2500, "fala")
            if block.get("hook"):
                block["hook"] = text(re.split(r"(?<=[.!?])\s", block["speech"], maxsplit=1)[0], 120, "gancho")
        if edit.get("game"):
            block["game"] = text(edit["game"], 90 if block.get("type") == "narrado" else 40, "jogo")
        if musical:
            if edit.get("response"):
                block["response"] = text(edit["response"], 60, "chamada")
            if edit.get("closing"):
                block["closing"] = text(edit["closing"], 200, "fala final")
            song = edit.get("song")
            if isinstance(song, list) and "song" in block and len(song) == len(block["song"]) and all(isinstance(v, str) and v.strip() for v in song):
                block["song"] = [text(v, 60, "verso") for v in song]
            if "bpm" in edit:
                block["bpm"] = int(round(number(edit["bpm"], 90, 130, "Andamento")))
            if "guia" in edit:
                block["guia"] = round(number(edit["guia"], 0, .6, "Guia"), 2)
            if "nomes" in edit:
                block["nomes"] = bool(edit["nomes"])
        if "pause" in edit:
            block["pause"] = round(number(edit["pause"], .5, 3, "Pausa"), 2)
    for key in ("mudancas", "nao_possivel"):
        items = answer.get(key) or []
        applied.append([text(i, 300, "item") for i in items if isinstance(i, str) and i.strip()][:12])
    return applied


def apply(spec, request, version, keepalive=lambda: None):
    """Reescreve o roteiro conforme o pedido e registra o que mudou em spec["edicoes_ia"]."""
    before = json.dumps(editable(spec), ensure_ascii=False, sort_keys=True)
    original, feedback = copy.deepcopy(spec), ""
    for attempt in range(2):
        spec = copy.deepcopy(original)
        answer = ask(prompt(spec, request, feedback), keepalive)
        if not isinstance(answer, dict):
            raise EditorError("A resposta da IA de edição veio em outro formato.")
        changes, missing = merge(spec, answer)
        feedback = timing_problem(spec)
        if not feedback:
            break
    if feedback:
        raise EditorError("As mudanças deixariam o vídeo fora do tempo. "+feedback+" Peça algo mais curto.")
    if json.dumps(editable(spec), ensure_ascii=False, sort_keys=True) == before:
        raise EditorError("A IA de edição não conseguiu aplicar nenhuma mudança. Reescreva o pedido com mais detalhes.")
    summary = answer.get("resumo") if isinstance(answer.get("resumo"), str) and answer["resumo"].strip() else "Roteiro ajustado conforme o pedido."
    spec.setdefault("edicoes_ia", []).append({"versao": version, "pedido": request, "resumo": text(summary, 300, "resumo"),
                                              "mudancas": changes, "nao_possivel": missing, "modelo": MODEL,
                                              "quando": int(time.time())})
    spec.pop("pedido_ia", None)
    return spec
