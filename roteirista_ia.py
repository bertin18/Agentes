"""Roteirista com Claude: planeja a pauta semanal com o contexto de métricas e de pesquisa de nichos.

Credenciais, na ordem: variável ANTHROPIC_API_KEY, arquivo dados/anthropic-key.txt ou o login feito com
`ant auth login`. Sem credencial ou sem o pacote `anthropic`, a pauta sai do molde local e o painel avisa.
"""
import json
import os
import re
import unicodedata

import cenas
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

CURIOSIDADES = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string"},
        "objetivo": {"type": "string"},
        "descricao": {"type": "string"},
        "perguntas": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "pilar": {"type": "string"},
                "serie": {"type": "string"},
                "pergunta": {"type": "string"},
                "titulo_short": {"type": "string"},
                "gancho": {"type": "string"},
                "fala": {"type": "string"},
                "imagem": {"type": "string"},
                "cenas": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "fala": {"type": "string"},
                        "destaque": {"type": "string"},
                        "gatilho": {"type": "string"},
                        "visual": {"type": "object", "properties": {
                            "tipo": {"type": "string", "enum": list(cenas.VISUAIS)},
                            "texto": {"type": "string"}, "estado": {"type": "string"}, "objeto": {"type": "string"},
                            "valor": {"type": "number"}, "unidade": {"type": "string"}, "veiculo": {"type": "string"},
                            "origem": {"type": "string"}, "destino": {"type": "string"},
                            "itens": {"type": "array", "items": {"type": "object", "properties": {
                                "rotulo": {"type": "string"}, "valor": {"type": "number"}, "unidade": {"type": "string"},
                                "gatilho": {"type": "string"}},
                                "required": ["rotulo", "valor"], "additionalProperties": False}},
                            "mensagens": {"type": "array", "items": {"type": "string"}},
                            "copia": {"type": "boolean"}, "espaco": {"type": "boolean"}},
                            "required": ["tipo"], "additionalProperties": False},
                    },
                    "required": ["fala", "destaque", "visual"], "additionalProperties": False}},
                "afirmacoes": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"texto": {"type": "string"}, "fonte": {"type": "string"}},
                    "required": ["texto", "fonte"], "additionalProperties": False}},
            },
            "required": ["pilar", "serie", "pergunta", "titulo_short", "gancho", "fala", "imagem", "cenas", "afirmacoes"],
            "additionalProperties": False}},
        "recomendacoes_usadas": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["titulo", "objetivo", "descricao", "perguntas", "recomendacoes_usadas"],
    "additionalProperties": False,
}

CHECAGEM = {
    "type": "object",
    "properties": {
        "itens": {"type": "array", "items": {
            "type": "object",
            "properties": {"indice": {"type": "integer"},
                           "status": {"type": "string", "enum": ["confirmado", "duvidoso", "errado"]},
                           "nota": {"type": "string"},
                           "links": {"type": "array", "items": {"type": "string"}}},
            "required": ["indice", "status", "nota", "links"], "additionalProperties": False}},
    },
    "required": ["itens"],
    "additionalProperties": False,
}

# Limites do Short: a checagem do pacote aceita de 25 a 45 s e a voz fala cerca de 0,08 s por caractere.
FALA = (380, 500)          # meta pedida ao modelo, em caracteres
FALA_CORTE = (300, 520)    # limite duro da montagem: toda pergunta vira Short
FALA_REVISAO = (FALA[0] - 40, FALA_CORTE[1])  # a revisão nunca aceita o que a montagem recusaria
GANCHO_PALAVRAS = 12
PERGUNTAS = (6, 8)
ABERTURAS_PROIBIDAS = ("você sabia", "voce sabia", "neste vídeo", "nesse vídeo", "olá", "oi pessoal", "fala galera",
                       "hoje vamos", "hoje eu vou")
PARECIDA = .6              # parte das palavras em comum a partir da qual duas perguntas contam como repetidas
VAZIAS = set("""a o as os um uma uns umas de da do das dos e em no na nos nas que por porque se para pra com como
quanto quanta quantos quantas qual quais quando onde o que e se voce voces a gente gente nos isso isto esse essa
aconteceria acontece acontecer seria sera fosse ser e e mesmo realmente verdade de verdade ao aos sua seu""".split())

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
    "curiosidades": f"""Formato: canal de explicações curtas para adolescentes e adultos. Cada pergunta vira um Short de
30 a 40 segundos e o episódio da semana junta todas as perguntas em sequência.

Em "mix_da_semana" vêm os pilares, o tema de cada um e quantas perguntas escrever por pilar (no total, de
{PERGUNTAS[0]} a {PERGUNTAS[1]}). Escolha perguntas concretas e visuais, que alguém digitaria na busca ou mandaria
para um amigo: "E se a Lua sumisse?", "Por que a gente boceja?", "Como o ChatGPT escolhe a próxima palavra?".
Nada de pergunta vaga ("Os mistérios do universo") nem de assunto já usado (lista em "perguntas_ja_usadas").
Cada pilar tem séries fixas (em "series"): encaixe cada pergunta numa série e varie as séries dentro do pilar.
Ciência: "E se…" (cenário hipotético), "Por que o corpo…" (como o corpo funciona), "Escala" (tamanhos, distâncias e
tempos comparados a coisas do dia a dia), "Mito ou verdade" (uma crença comum conferida). Tecnologia e IA: "Recurso
escondido" (uma função útil que pouca gente usa), "Como funciona" (o que acontece por dentro), "Verdade ou golpe"
(uma promessa ou boato de tecnologia conferido).

Pilar de notícias: use somente fatos de "noticias_recentes", que foram pesquisadas na web nesta semana, e cite a
fonte e a data de lá. Explique o contexto em termos simples ("o que aconteceu, por que importa, o que vem
depois"), sem opinião, sem tomar partido e sem prever resultado. Evite notícias centradas em mortes, violência ou
eleições. Se "noticias_recentes" estiver vazio, escreva as perguntas desse pilar sobre ciência ou tecnologia.
Pilar de tecnologia e IA: explique como funciona e o que é exagero; nada de recomendar produto, ação ou investimento.
Tecnologia muda rápido: diga na fala de quando é a informação ("em 2026", "na versão atual") e registre a data na
fonte. Marcas e aplicativos só aparecem citados pelo nome, nunca com logo ou como se o canal falasse por eles.

Para cada pergunta:
- "pilar": o nome do pilar, igual ao de "mix_da_semana".
- "serie": o nome da série, igual a uma das "series" do pilar.
- "pergunta": a pergunta em si, até 90 caracteres.
- "titulo_short": título do Short no YouTube, até 90 caracteres, com a curiosidade em primeiro plano. Sem caixa alta
  gritada, sem emoji e sem prometer o que a fala não entrega.
- "gancho": a primeira frase da fala, até {GANCHO_PALAVRAS} palavras. Precisa prender em 2 segundos: a pergunta dita de
  um jeito provocador ou, de preferência, o número ou a consequência mais surpreendente primeiro ("Sem a Lua, o
  dia teria seis horas."). Proibido começar com "Você sabia", "Neste vídeo",
  "Olá" ou "Hoje vamos".
- "fala": o texto completo narrado, de {FALA[0]} a {FALA[1]} caracteres, começando exatamente pelo gancho. Depois do
  gancho, responda em dois ou três passos com uma imagem concreta e uma comparação com algo do dia a dia
  ("é como encher um estádio de futebol com..."). Termine com uma virada: um detalhe extra que surpreende, seguido de
  uma pergunta curta para o público responder nos comentários. Tom de conversa, frases curtas, segunda pessoa.
  A fala é lida por voz sintética: escreva unidades por extenso ("quilômetros", não "km"), evite siglas, símbolos,
  parênteses e listas, e escreva números grandes de forma falada ("cerca de trezentos mil quilômetros").
- "imagem": a cena que aparece na tela durante a fala, até 300 caracteres, concreta o bastante para gerar ou buscar
  uma imagem (o que aparece, de que ângulo, em que luz). Sem texto escrito na imagem, sem rosto de pessoa real e sem
  logo de marca.
- "cenas": a fala contada como uma história em 4 a 7 cenas animadas, uma ideia por cena. Em cada cena:
  "fala" é o trecho da fala dito naquela cena (os trechos, juntos e na ordem, formam a fala inteira, sem mudar
  nenhuma palavra); "destaque" é o rótulo que aparece junto da animação, até 40 caracteres, de preferência o número ou a palavra-chave
  daquele trecho ("1.600 km/h", "6 meses no escuro"); "gatilho" é a palavra da fala daquela cena, escrita igual,
  em que a animação aparece e que fica destacada na legenda (por exemplo "meses" ou "Lua"); "visual" é a animação, escolhida do catálogo abaixo, com os
  parâmetros que fizerem sentido. A primeira cena mostra o gancho e a última a pergunta para os comentários
  (tipo "comentario"). Na comparação, cada item pode ter o próprio "gatilho", a palavra da fala em que a barra
  dele aparece. Varie os tipos: a mesma animação no máximo duas vezes por pergunta. Na tela, unidades
  abreviadas e algarismos são bem-vindos (só a fala precisa vir por extenso).
  Catálogo de animações:
{cenas.catalog_text()}
- "afirmacoes": cada fato, número ou explicação da fala, com a fonte de onde ele vem (instituição e página ou
  publicação: NASA, ESA, INPE, Fiocruz, um artigo, um livro-texto ou o veículo da notícia com a data). Só use fatos que
  você sabe de onde vêm; se não tiver certeza de um número, não use o número. Em cenários "e se", deixe claro na fala
  o que é estimativa.

Regras do canal: o canal não é para crianças. Sobre o corpo humano, explique como funciona, nunca dê conselho médico,
diagnóstico ou dieta. Nada de conselho financeiro ou jurídico. Pessoas reais só aparecem como parte factual de uma
notícia, sem juízo sobre elas. Nada de marcas ou personagens de terceiros como tema principal. Não peça para curtir
ou se inscrever.

Escreva também: "titulo" do episódio semanal (até 70 caracteres), "objetivo" (uma frase sobre o fio da semana),
"descricao" do episódio para o YouTube (até 600 caracteres, sem hashtags, sem lista de links). Todas as perguntas
são publicadas como Shorts, uma por dia.""",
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
    profile = {k: v for k, v in spec["profile"].items() if k != "catalog"}
    data = {"perfil": profile, "semana": spec["week"], "pautas_anteriores": [p["theme"] for p in spec["previous"]][-12:]}
    if spec.get("pedidos"):
        data["pedidos_do_dono"] = spec["pedidos"]
    if fmt == "curiosidades":
        data["mix_da_semana"] = [{k: t[k] for k in ("pilar", "tema", "abrange", "perguntas", "series") if k in t}
                                 for t in spec.get("mix", [])]
        data["perguntas_ja_usadas"] = used_questions(spec)[-80:]
        if any(t.get("atual") for t in spec.get("mix", [])):
            data["noticias_recentes"] = spec.get("_noticias", "")
    if fmt == "narrado":
        used = {p["theme"] for p in spec["previous"]}
        data["ideias_do_catalogo"] = [{"titulo": e["title"], "objetivo": e["goal"], "referencia": e["reference"]}
                                      for e in spec["profile"].get("catalog", []) if e["title"] not in used][:5]
    text = (RULES[fmt] + "\n\nDados do canal:\n" + json.dumps(data, ensure_ascii=False) +
            "\n\nContexto da empresa:\n" + (contexto.prompt_text(ctx) or "Ainda não há relatórios."))
    messages = [{"role": "user", "content": text}]
    answer = call(messages, SCHEMAS[fmt])
    if fmt != "curiosidades":
        return answer
    # revisão de qualidade: o que fugir das regras volta para o modelo uma vez, com a lista do que corrigir
    problems = review(answer, spec)
    if problems:
        messages += [{"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)},
                     {"role": "user", "content": "A revisão do estúdio encontrou estes problemas:\n- " + "\n- ".join(problems) +
                      "\nDevolva a pauta inteira corrigida, no mesmo formato. Mantenha o que já estava bom."}]
        answer = call(messages, SCHEMAS[fmt])
    answer["_conversa"] = messages
    answer["_semana"] = spec["week"]
    return answer


SCHEMAS = {"ritmos": RITMOS, "narrado": NARRADO, "curiosidades": CURIOSIDADES}


def call(messages, schema, effort="high"):
    anthropic, api = client()
    try:
        with api.beta.messages.stream(
            model=model(), max_tokens=32000, system=SYSTEM,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            messages=messages,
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


def used_questions(spec):
    return [q for p in spec["previous"] for q in p.get("questions", [])]


def plain(text):
    text = unicodedata.normalize("NFKD", str(text).lower())
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", "".join(c for c in text if not unicodedata.combining(c))).split())


def keywords(text):
    return {w[:5] for w in plain(text).split() if w not in VAZIAS and len(w) > 1}


def similar(a, b):
    """Mesma pergunta com outras palavras: compara as raízes das palavras de conteúdo."""
    x, y = keywords(a), keywords(b)
    if not x or not y:
        return plain(a) == plain(b)
    return len(x & y) / len(x | y) >= PARECIDA


def review(answer, spec):
    """Confere as regras de qualidade do formato de curiosidades. Devolve a lista do que corrigir."""
    problems = []
    items = answer.get("perguntas") or []
    if not PERGUNTAS[0] <= len(items) <= PERGUNTAS[1]:
        problems.append(f"A pauta tem {len(items)} perguntas; escreva de {PERGUNTAS[0]} a {PERGUNTAS[1]}.")
    for topic in spec.get("mix", []):
        if not topic.get("atual") or spec.get("_noticias"):
            if not any(plain(i.get("pilar", "")) == plain(topic["pilar"]) for i in items):
                problems.append(f"Faltam perguntas do pilar \"{topic['pilar']}\" ({topic['perguntas']} pedidas).")
    old = used_questions(spec)
    for n, item in enumerate(items):
        label = f"Pergunta {n} (\"{str(item.get('pergunta', ''))[:60]}\")"
        fala, gancho = str(item.get("fala", "")).strip(), str(item.get("gancho", "")).strip()
        words = len(gancho.split())
        if words > GANCHO_PALAVRAS:
            problems.append(f"{label}: o gancho tem {words} palavras; use até {GANCHO_PALAVRAS}.")
        if plain(gancho) and not plain(fala).startswith(plain(gancho)):
            problems.append(f"{label}: a fala precisa começar exatamente pelo gancho.")
        if plain(fala).startswith(tuple(plain(a) for a in ABERTURAS_PROIBIDAS)):
            problems.append(f"{label}: troque a abertura; \"Você sabia\", \"Neste vídeo\", \"Olá\" e \"Hoje vamos\" não prendem.")
        if not FALA_REVISAO[0] <= len(fala) <= FALA_REVISAO[1]:
            problems.append(f"{label}: a fala tem {len(fala)} caracteres; escreva de {FALA[0]} a {FALA[1]} para o Short ficar entre 30 e 40 segundos.")
        if re.search(r"\b(km|kg|cm|mm|m/s|km/h)\b|[%(){}\[\]#@]", fala, re.I):
            problems.append(f"{label}: a voz sintética lê mal siglas, símbolos e parênteses; escreva por extenso.")
        problems += [f"{label}: {p}." for p in cenas.problems(fala, item.get("cenas"))]
        claims = item.get("afirmacoes") or []
        if not claims or any(not str(c.get("fonte", "")).strip() for c in claims):
            problems.append(f"{label}: liste cada fato da fala em \"afirmacoes\", cada um com a fonte.")
        if any(similar(item.get("pergunta", ""), q) for q in old):
            problems.append(f"{label}: já foi usada em outra semana; troque por uma pergunta nova.")
        if any(similar(item.get("pergunta", ""), other.get("pergunta", "")) for other in items[:n]):
            problems.append(f"{label}: repete outra pergunta desta pauta.")
    return problems


NEWS_RULES = """Você é o pesquisador de pauta do canal de explicações curtas. Busque na web as notícias globais
dos últimos 7 dias (até a data em "semana") que renderiam um Short explicativo de 30 segundos para o público
brasileiro: descobertas científicas, lançamentos e decisões sobre tecnologia e IA, espaço, clima e acontecimentos
internacionais importantes. Evite notícias centradas em mortes, violência, eleições ou disputas partidárias.

Liste de 4 a 6 notícias. Para cada uma: título curto, data, o que aconteceu em duas frases, por que importa em uma
frase, e de um a dois links de veículos ou instituições confiáveis. Responda em texto simples, em português."""


def research_news(spec):
    """Pesquisa as notícias da semana para o pilar de notícias. Devolve texto ou "" se não der."""
    if not any(t.get("atual") for t in spec.get("mix", [])):
        return ""
    anthropic, api = client()
    messages = [{"role": "user", "content": NEWS_RULES + "\n\nsemana: " + spec["week"]}]
    try:
        message = searched(api, messages, 10, "medium")
    except (anthropic.APIConnectionError, anthropic.AuthenticationError, anthropic.APIStatusError):
        return ""
    if message.stop_reason in ("refusal", "max_tokens", "pause_turn"):
        return ""
    return "".join(b.text for b in message.content if b.type == "text").strip()[:8000]


def searched(api, messages, uses, effort):
    """Chamada com busca na web, retomando as pausas do servidor."""
    for _ in range(4):
        with api.beta.messages.stream(
            model=model(), max_tokens=32000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": effort},
            tools=[{"type": "web_search_20260318", "name": "web_search", "max_uses": uses}],
            messages=messages,
        ) as stream:
            message = stream.get_final_message()
        if message.stop_reason != "pause_turn":
            break
        messages = messages + [{"role": "assistant", "content": message.content}]
    return message


CHECK_RULES = """Você é o checador de fatos do canal de curiosidades. Para cada pergunta, confira na web cada
afirmação listada e qualquer outro número ou explicação científica da fala. Use fontes confiáveis (agências
espaciais, universidades, institutos de pesquisa, enciclopédias e artigos revisados).

Status por pergunta:
- "confirmado": tudo o que a fala afirma se sustenta.
- "duvidoso": algo é exagerado, impreciso, simplificado demais ou não foi possível confirmar.
- "errado": pelo menos uma afirmação é falsa.
Em "nota", diga em uma ou duas frases o que conferiu e, se não for "confirmado", o que está errado e qual é o dado
correto. Em "links", ponha de um a três endereços que você consultou. "indice" é o da lista abaixo.

Responda somente com um objeto JSON, sem texto antes ou depois:
{"itens": [{"indice": 0, "status": "confirmado", "nota": "...", "links": ["https://..."]}]}"""


def check(answer):
    """Checador de fatos com busca na web. Devolve {"itens": [...]} ou levanta Unavailable."""
    anthropic, api = client()
    data = [{"indice": n, "pergunta": q["pergunta"], "fala": q["fala"], "afirmacoes": q["afirmacoes"]}
            for n, q in enumerate(answer["perguntas"])]
    messages = [{"role": "user", "content": CHECK_RULES + "\n\nData de publicação: " + str(answer.get("_semana", "")) +
                 "\n\nPerguntas:\n" + json.dumps(data, ensure_ascii=False)}]
    try:
        message = searched(api, messages, 4 * len(data), "medium")
    except anthropic.APIConnectionError as exc:
        raise Unavailable("Sem conexão com a API da Anthropic.") from exc
    except (anthropic.AuthenticationError, anthropic.APIStatusError) as exc:
        raise Unavailable("A API recusou a checagem de fatos.") from exc
    if message.stop_reason in ("refusal", "max_tokens", "pause_turn"):
        raise Unavailable("O checador não concluiu a checagem.")
    body = "".join(b.text for b in message.content if b.type == "text")
    found = re.search(r"\{.*\}", body, re.S)
    try:
        result = json.loads(found.group(0)) if found else None
    except ValueError:
        result = None
    if not isinstance(result, dict) or not isinstance(result.get("itens"), list):
        raise Unavailable("O checador devolveu um formato inesperado.")
    items = {}
    for item in result["itens"]:
        if isinstance(item, dict) and type(item.get("indice")) is int and 0 <= item["indice"] < len(data) \
                and item.get("status") in ("confirmado", "duvidoso", "errado"):
            links = [l for l in item.get("links") or [] if isinstance(l, str) and l.startswith("http")][:3]
            items[item["indice"]] = {"indice": item["indice"], "pergunta": data[item["indice"]]["pergunta"],
                                     "status": item["status"], "nota": fit(item.get("nota") or "Sem nota.", 500, "nota"),
                                     "links": links}
    missing = [n for n in range(len(data)) if n not in items]
    for n in missing:
        items[n] = {"indice": n, "pergunta": data[n]["pergunta"], "status": "duvidoso",
                    "nota": "O checador não avaliou esta pergunta.", "links": []}
    return {"itens": [items[n] for n in range(len(data))]}


def fix_facts(answer, spec, result):
    """Uma rodada de correção: o roteirista reescreve as perguntas que o checador marcou como erradas."""
    wrong = [i for i in result["itens"] if i["status"] == "errado"]
    if not wrong:
        return answer
    messages = answer.get("_conversa") or []
    notes = "\n".join(f"- Pergunta {i['indice']}: {i['nota']}" for i in wrong)
    messages = messages + [{"role": "assistant", "content": json.dumps({k: v for k, v in answer.items() if not k.startswith("_")}, ensure_ascii=False)},
                           {"role": "user", "content": "O checador de fatos encontrou erros:\n" + notes +
                            "\nCorrija essas falas com o dado certo ou troque a pergunta. Devolva a pauta inteira, no mesmo formato."}]
    fixed = call(messages, CURIOSIDADES)
    try:
        from_curiosidades(spec, fixed)
    except (ValueError, KeyError, TypeError, studio.Problem):
        return answer
    fixed["_conversa"] = messages
    fixed["_semana"] = spec["week"]
    return fixed


def scenes_from(q):
    """Cenas do roteiro no formato da montagem: trecho da fala, destaque e visual."""
    out = []
    for sc in q["cenas"]:
        visual = {k: v for k, v in sc["visual"].items() if v not in (None, "", [])}
        out.append({"speech": " ".join(str(sc["fala"]).split()), "destaque": fit(sc.get("destaque") or " ", 40, "destaque"),
                    "visual": visual, **({"gatilho": " ".join(str(sc["gatilho"]).split())[:40]} if str(sc.get("gatilho") or "").strip() else {})})
    return out


def from_curiosidades(spec, answer):
    items = answer["perguntas"]
    if not 4 <= len(items) <= 10:
        raise ValueError("A pauta de curiosidades veio com um número inválido de perguntas.")
    cuts = list(range(len(items)))  # cada pergunta vira um Short
    for i in cuts:
        size = len(items[i]["fala"].strip())
        if not FALA_CORTE[0] <= size <= FALA_CORTE[1]:
            raise ValueError(f"A fala da pergunta {i} tem {size} caracteres e não cabe num Short de 25 a 45 segundos.")
    blocks = []
    for q in items:
        claims = [{"text": fit(c["texto"], 300, "afirmação"), "source": fit(c["fonte"], 300, "fonte")}
                  for c in q["afirmacoes"] if str(c.get("texto", "")).strip() and str(c.get("fonte", "")).strip()][:8]
        blocks.append({"pillar": fit(q.get("pilar") or "Geral", 40, "pilar"), "series": fit(q.get("serie") or "Geral", 40, "série"), "heading": fit(q["pergunta"], 90, "pergunta"), "speech": fit(q["fala"], 900, "fala"),
                       "hook": fit(q["gancho"], 120, "gancho"), "image": fit(q["imagem"], 300, "imagem"),
                       "short_title": fit(q["titulo_short"], 90, "título do Short"), "claims": claims, "pause": 1.0,
                       **({"scenes": scenes_from(q)} if not cenas.problems(q["fala"].strip(), q.get("cenas")) else {})})
    source = {"title": fit(answer["titulo"], 100, "título"), "goal": fit(answer["objetivo"], 280, "objetivo"),
              "description": fit(answer["descricao"], 900, "descrição"), "mix_topics": spec.get("mix_topics", []),
              "reference": fit("; ".join(dict.fromkeys(c["source"] for b in blocks for c in b["claims"])) or "Sem fontes.", 900, "referência"),
              "cuts": cuts, "blocks": blocks}
    return episode.plan(spec["profile"], [], spec["week"], idea=source)


def checked(spec, answer):
    """Checa os fatos (se ativado), corrige uma vez o que estiver errado e monta a pauta."""
    if os.environ.get("CORTE_CHECAGEM", "1") == "0":
        return from_curiosidades(spec, answer), {"modelo": "desativada", "itens": [], "aviso": "Checagem de fatos desativada."}
    record = {"modelo": model(), "itens": [], "aviso": ""}
    try:
        result = check(answer)
        if any(i["status"] == "errado" for i in result["itens"]):
            fixed = fix_facts(answer, spec, result)
            if fixed is not answer:
                answer.clear()
                answer.update(fixed)
                result = check(answer)
                record["corrigida"] = True
        record["itens"] = result["itens"]
    except Unavailable as exc:
        record["aviso"] = "Fatos não checados: " + str(exc)
    return from_curiosidades(spec, answer), record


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
    if fmt == "curiosidades":
        # sem molde local: curiosidade sem fato checado não vai ao ar. A falha vira nova tentativa do pacote.
        try:
            spec = {**spec, "_noticias": research_news(spec)}
            answer = ask(fmt, spec, ctx)
            result, record["checagem"] = checked(spec, answer)
        except Unavailable as exc:
            raise RuntimeError("Roteirista de curiosidades: " + str(exc)) from exc
        if any(t.get("atual") for t in spec.get("mix", [])) and not spec["_noticias"]:
            record["aviso"] = "Sem notícias da semana: a pesquisa na web não respondeu, o pilar de notícias virou ciência ou tecnologia."
        pending = review(answer, spec)
        if pending:
            record["qualidade"] = [fit(p, 300, "pendência") for p in pending][:10]
        record["aplicadas"] = [fit(r, 300, "recomendação") for r in answer["recomendacoes_usadas"]
                              if isinstance(r, str) and r.strip()][:8]
        result["contexto"] = record
        return result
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
