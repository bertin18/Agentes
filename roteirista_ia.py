"""Roteirista com Claude: planeja a pauta semanal com o contexto de métricas e de pesquisa de nichos.

Credenciais, na ordem: variável ANTHROPIC_API_KEY, arquivo dados/anthropic-key.txt ou o login feito com
`ant auth login`. Sem credencial ou sem o pacote `anthropic`, a pauta sai do molde local e o painel avisa.
"""
import json
import os

import contexto
import episode
import server as studio

DEFAULT_MODEL = "claude-opus-5-5"

SYSTEM = """Você é o roteirista do Estúdio Corte, que produz vídeos para YouTube e Shorts em português do Brasil.
Escreva textos originais, sem personagens, marcas ou músicas de terceiros. Não invente fatos.
A meta da empresa é publicar em volume com alcance crescente.
Você recebe o perfil do canal, as pautas já usadas e o contexto mais recente da empresa: o relatório do Analista
de métricas e o ranking da pesquisa de nichos. Em "pedidos_do_dono" vêm os comentários do dono sobre as últimas
pautas: siga-os sempre que couberem no formato. Use esse contexto quando ele se aplicar ao canal e diga, em
"recomendacoes_usadas", quais recomendações você aplicou e como. Se nada se aplicar, deixe a lista vazia."""

RITMOS = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string"},
        "objetivo": {"type": "string"},
        "jogos": {"type": "array", "items": {"type": "string"}},
        "abertura": {"type": "string"},
        "encerramento": {"type": "string"},
        "recomendacoes_usadas": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["titulo", "objetivo", "jogos", "abertura", "encerramento", "recomendacoes_usadas"],
    "additionalProperties": False,
}

NARRADO = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string"},
        "objetivo": {"type": "string"},
        "referencia": {"type": "string"},
        "blocos": {"type": "array", "items": {
            "type": "object",
            "properties": {"titulo": {"type": "string"}, "fala": {"type": "string"}},
            "required": ["titulo", "fala"], "additionalProperties": False}},
        "cortes": {"type": "array", "items": {"type": "integer"}},
        "recomendacoes_usadas": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["titulo", "objetivo", "referencia", "blocos", "cortes", "recomendacoes_usadas"],
    "additionalProperties": False,
}

RULES = {
    "ritmos": """Formato: brincadeira musical para crianças pequenas, episódio de 8 a 10 minutos.
Proponha o tema da semana: um título curto (até 60 caracteres), o objetivo pedagógico (até 120 caracteres),
exatamente três nomes de jogos (até 40 caracteres cada), uma frase de abertura (até 200 caracteres) e uma frase
de encerramento (até 200 caracteres). O episódio é musical: a trilha original toca sem parar, as falas entram
por cima da música e cada jogo termina com um refrão de palmas e gestos. Por isso, a abertura e o encerramento
devem ser curtos, alegres e fáceis de cantar junto (de preferência até 90 caracteres). Os ritmos, gestos, refrões
e falas de cada rodada são gerados pelo estúdio.""",
    "narrado": """Formato: episódio narrado. Escreva de 6 a 14 blocos; cada bloco tem um título (até 90 caracteres)
e a fala completa (até 2500 caracteres). Em "cortes", indique dois índices distintos (começando em 0) de blocos
que funcionem sozinhos como Shorts de 25 a 45 segundos. Em "referencia", resuma as fontes ou ideias usadas.""",
}


class Unavailable(Exception):
    pass


def fit(value, limit, label):
    """Aceita texto do modelo cortando o excesso no último espaço, sem deixar campo vazio."""
    if isinstance(value, str) and len(value.strip()) > limit:
        value = value.strip()[:limit].rsplit(" ", 1)[0]
    return studio.clean(value, limit, label)


def model():
    with studio.database() as db:
        chosen = studio.paperclip.setting(db, "roteirista_modelo")
    return os.environ.get("CORTE_ROTEIRISTA_MODELO") or chosen or DEFAULT_MODEL


def client():
    try:
        import anthropic
    except ImportError as exc:
        raise Unavailable("Instale o pacote anthropic (py -3 -m pip install anthropic).") from exc
    keyfile = studio.DATA / "anthropic-key.txt"
    if not os.environ.get("ANTHROPIC_API_KEY") and keyfile.is_file():
        return anthropic, anthropic.Anthropic(api_key=keyfile.read_text(encoding="utf8").strip())
    try:
        return anthropic, anthropic.Anthropic()
    except Exception as exc:
        raise Unavailable("Configure a chave da Anthropic para o roteirista.") from exc


def ask(fmt, spec, ctx):
    anthropic, api = client()
    profile = {k: v for k, v in spec["profile"].items() if k != "catalog"}
    data = {"perfil": profile, "semana": spec["week"], "pautas_anteriores": [p["theme"] for p in spec["previous"]][-12:]}
    if spec.get("pedidos"):
        data["pedidos_do_dono"] = spec["pedidos"]
    if fmt == "narrado":
        used = {p["theme"] for p in spec["previous"]}
        data["ideias_do_catalogo"] = [{"titulo": e["title"], "objetivo": e["goal"], "referencia": e["reference"]}
                                      for e in spec["profile"].get("catalog", []) if e["title"] not in used][:5]
    text = (RULES[fmt] + "\n\nDados do canal:\n" + json.dumps(data, ensure_ascii=False) +
            "\n\nContexto da empresa:\n" + (contexto.prompt_text(ctx) or "Ainda não há relatórios."))
    try:
        with api.beta.messages.stream(
            model=model(), max_tokens=32000, system=SYSTEM,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "high", "format": {"type": "json_schema",
                                                        "schema": NARRADO if fmt == "narrado" else RITMOS}},
            messages=[{"role": "user", "content": text}],
        ) as stream:
            message = stream.get_final_message()
    except anthropic.AuthenticationError as exc:
        raise Unavailable("A chave da Anthropic foi recusada.") from exc
    except anthropic.APIConnectionError as exc:
        raise Unavailable("Sem conexão com a API da Anthropic.") from exc
    except anthropic.APIStatusError as exc:
        raise Unavailable(f"A API da Anthropic recusou o pedido (HTTP {exc.status_code}).") from exc
    if message.stop_reason in ("refusal", "max_tokens"):
        raise Unavailable("O modelo não concluiu a pauta.")
    return json.loads(next(b.text for b in message.content if b.type == "text"))


def from_ritmos(spec, answer):
    games = [fit(g, 40, "jogo") for g in answer["jogos"]]
    if len(games) != 3 or len(set(games)) != 3:
        raise ValueError("A pauta precisa de três jogos distintos.")
    idea = (fit(answer["titulo"], 60, "título"), fit(answer["objetivo"], 120, "objetivo"), games)
    plan = episode.plan(spec["profile"], spec["previous"], spec["week"], idea=idea)
    opening = fit(answer["abertura"], 200, "abertura")
    prefix = episode.OPENING + idea[0] + ". "
    first = plan["blocks"][0]["speech"]
    if first.startswith(prefix):
        plan["blocks"][0]["speech"] = opening + " " + first[len(prefix):]
    plan["blocks"][-1]["closing"] = fit(answer["encerramento"], 200, "encerramento")
    return plan


def from_narrado(spec, answer):
    blocks = answer["blocos"]
    cuts = answer["cortes"]
    if not 3 <= len(blocks) <= 40 or len(cuts) != 2 or cuts[0] == cuts[1] or any(not 0 <= i < len(blocks) for i in cuts):
        raise ValueError("A pauta narrada veio com blocos ou cortes inválidos.")
    source = {"title": fit(answer["titulo"], 100, "título"), "goal": fit(answer["objetivo"], 280, "objetivo"),
              "reference": fit(answer["referencia"], 900, "referência"), "cuts": cuts,
              "blocks": [{"heading": fit(b["titulo"], 90, "título do bloco"),
                          "speech": fit(b["fala"], 2500, "narração")} for b in blocks]}
    profile = {**spec["profile"], "catalog": [source]}
    return episode.plan(profile, [], spec["week"])


def plan(spec):
    """Devolve a pauta completa com o registro do contexto usado em spec["contexto"]."""
    try:
        contexto.sync()
    except (studio.paperclip.BridgeError, KeyError, TypeError, ValueError):
        pass
    ctx = contexto.latest()
    fmt = spec["profile"].get("format", "ritmos")
    record = {"modelo": model(), "fontes": contexto.sources(ctx), "aplicadas": [], "aviso": ""}
    try:
        answer = ask(fmt, spec, ctx)
        result = from_narrado(spec, answer) if fmt == "narrado" else from_ritmos(spec, answer)
        record["aplicadas"] = [fit(r, 300, "recomendação") for r in answer["recomendacoes_usadas"]
                              if isinstance(r, str) and r.strip()][:8]
    except (Unavailable, ValueError, KeyError, TypeError, StopIteration, studio.Problem) as exc:
        result = episode.plan(spec["profile"], spec["previous"], spec["week"])
        record.update(modelo="molde local", aviso="Pauta feita pelo molde local: " + str(exc)[:300])
    result["contexto"] = record
    return result
