"""Pautas, blocos musicais e intervalos editoriais do primeiro canal."""
import hashlib
import json
import random

CHANNEL = {"name": "Oficina de Ritmos", "niche": "Brincadeiras musicais", "audience": "3 a 5 anos",
           "language": "pt-BR", "voice": "pt_BR-cadu-medium", "kids": True,
           "identity": "Formas e gestos", "cadence": "semanal", "timezone": "America/Sao_Paulo"}
THEMES = [
    ("O eco das palmas", "Ouvir e reproduzir uma sequência", ["O eco responde", "O pé entra na roda", "O eco faz silêncio"]),
    ("O trem dos sons", "Manter uma pulsação", ["Passos na estação", "Rodas em movimento", "O trem descansa"]),
    ("Chuva de dedinhos", "Distinguir timbres", ["As primeiras gotas", "A chuva no telhado", "A chuva vai embora"]),
    ("O baile das formas", "Reconhecer um sinal e responder", ["O círculo chama", "A estrela responde", "Todos no baile"]),
    ("Passinhos na areia", "Alternar dois movimentos", ["Pegadas pequenas", "Uma trilha diferente", "O caminho de volta"]),
    ("O jardim que acorda", "Perceber som e pausa", ["Uma semente", "Duas folhinhas", "O jardim inteiro"]),
]
GESTURES = {
    "clap": ("Palma", "bata uma palma"),
    "foot": ("Pé", "toque o chão com o pé"),
    "tap": ("Toque", "toque de leve nos joelhos"),
    "rest": ("Pausa", "espere em silêncio"),
}
INTRO = ["Escute primeiro e depois tente comigo.", "Vamos experimentar este som?",
         "Olhe a forma e escute o ritmo.", "Agora vamos brincar de eco.", "Vamos juntar os gestos."]
RESPONSES = ["Sua vez!", "Pode começar!", "Agora é com você!"]
# formato musical: falas curtas cantadas sobre a trilha, sem pausas em silêncio
SING = {"clap": "bate palma", "foot": "pé no chão", "tap": "mão no joelho"}
CALLS = ["Mais uma vez!", "Agora mais rápido!", "Escute e responda!", "Todo mundo junto!", "Vamos lá!"]
CLOSINGS = ["Isso!", "Muito bem!", "Que som bonito!", "Arrasou!"]
OPENING = "Olá! Hoje a música é "
REFRAIN = ["Vem dançar com a gente!", "Todo mundo no ritmo!", "Que música bonita!"]

# Canal de explicações curtas: uma pergunta por Short e um episódio semanal que junta as perguntas da semana.
# Pilares por semana: ciência e tecnologia e IA (notícias globais entram depois, ver PILLARS).
CURIOSIDADES = {"name": "Explica Rápido", "niche": "Ciência, tecnologia e IA, e notícias do mundo explicadas",
                "audience": "Adolescentes e adultos curiosos", "language": "pt-BR", "voice": "pt_BR-cadu-medium",
                "kids": False, "identity": "Uma pergunta concreta por vídeo, resposta visual e fato checado",
                "cadence": "semanal", "timezone": "America/Sao_Paulo", "format": "curiosidades"}
# pilar, perguntas por semana, temas em rodízio (nome, o que abrange), precisa de notícias recentes, séries fixas
# Notícias globais começam desligadas (decisão do dono): ligue com CORTE_NOTICIAS=1 quando houver pauta diária.
PILLARS = [
    ("Ciência", 3, [
        ("Espaço", "planetas, estrelas, Lua, astronautas e o que aconteceria no espaço"),
        ("Corpo humano", "sentidos, sono, reflexos, órgãos e comportamentos do corpo, sem conselho médico"),
        ("E se…", "cenários hipotéticos com resposta baseada em física, química ou biologia"),
        ("Planeta Terra", "clima, oceanos, vulcões, terremotos e fenômenos naturais"),
        ("Física do dia a dia", "por que objetos e fenômenos comuns funcionam como funcionam"),
        ("Animais", "habilidades, recordes e comportamentos estranhos de animais reais"),
    ], False, ["E se…", "Por que o corpo…", "Escala", "Mito ou verdade"]),
    ("Tecnologia e IA", 3, [
        ("Inteligência artificial", "como a IA funciona, o que ela consegue e não consegue fazer, mitos comuns"),
        ("Como funciona", "aparelhos e serviços do dia a dia: celular, internet, GPS, baterias, chips"),
        ("Futuro próximo", "tecnologias em teste ou chegando: robôs, energia, foguetes, carros autônomos"),
    ], False, ["Recurso escondido", "Como funciona", "Verdade ou golpe"]),
    ("Notícias globais", 2, [
        ("Notícia da semana explicada", "um fato importante dos últimos 7 dias no mundo, com contexto e sem opinião"),
        ("Ciência e tecnologia na notícia", "uma descoberta, lançamento ou decisão recente explicada em termos simples"),
    ], True, ["A notícia em 40 segundos"]),
]
CATEGORIES = [t for _, _, topics, _, _ in PILLARS for t in topics]


def news_enabled():
    import os
    return os.environ.get("CORTE_NOTICIAS") == "1"

def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def mix(previous):
    """Temas da semana: em cada pilar, o tema menos usado, sem repetir o da semana anterior."""
    used=[t for item in previous for t in (item.get("mix_topics") or [])]
    last=set((previous[-1].get("mix_topics") or []) if previous else [])
    result=[]
    for pillar,count,topics,fresh,series in PILLARS:
        if fresh and not news_enabled():
            continue
        choices=[t for t in topics if t[0] not in last] or topics
        name,scope=min(choices,key=lambda t:(used.count(t[0]),topics.index(t)))
        result.append({"pilar":pillar,"tema":name,"abrange":scope,"perguntas":count,"atual":fresh,"series":series})
    return result


def choose(profile,previous):
    used = [item["theme"] for item in previous]
    if profile.get("format")=="curiosidades":
        topics=mix(previous)
        return {"title":"Explicações da semana","goal":"Perguntas sobre "+", ".join(t["tema"] for t in topics),"mix":topics}
    if profile.get("format")=="narrado":
        source=next((e for e in profile.get("catalog",[]) if e["title"] not in used),None)
        if source is None:
            raise ValueError("Envie uma referência de conteúdo para o próximo episódio narrado no perfil do canal.")
        return source
    choices = [theme for theme in THEMES if theme[0] not in used[-3:]]
    return min(choices, key=lambda t: used.count(t[0]))


def brief(profile,previous,week):
    theme=choose(profile,previous)
    title,goal=(theme["title"],theme["goal"]) if isinstance(theme,dict) else theme[:2]
    result={"theme":title,"title":title,"novelty":goal,"week":week,"profile":profile,
            "previous":[{"theme":p["theme"],**({"mix_topics":p["mix_topics"]} if p.get("mix_topics") else {}),
                         **({"questions":questions(p)} if questions(p) else {})} for p in previous]}
    if isinstance(theme,dict) and theme.get("mix"):
        result.update(mix=theme["mix"],mix_topics=[t["tema"] for t in theme["mix"]])
    return result


def questions(spec):
    """Perguntas já usadas num pacote pronto (para o roteirista não repetir)."""
    return [b["game"] for b in spec.get("blocks",[]) if b.get("type")=="narrado"]


def plan(profile, previous, week, idea=None):
    """idea=(título, objetivo, [três jogos]) substitui o tema do catálogo fixo no formato de ritmos."""
    if profile.get("format")=="curiosidades" and idea is None:
        raise ValueError("O canal de curiosidades precisa do roteirista com Claude: configure a chave da Anthropic.")
    theme=idea or choose(profile,previous)
    if profile.get("format") in ("narrado","curiosidades"):
        source=theme
        extras=("hook","image","claims","short_title","pillar","series","scenes")
        blocks=[{"type":"narrado","game":b["heading"],"speech":b["speech"],"pause":b.get("pause",1.5),
                 "round":i+1,**{k:b[k] for k in extras if k in b}} for i,b in enumerate(source["blocks"])]
        result={"theme":source["title"],"title":source["title"],"goal":source["goal"],"blocks":blocks,
                "cuts":source["cuts"],"novelty":source["goal"],"reference":source["reference"],
                "profile":{k:v for k,v in profile.items() if k!="catalog"},"week":week}
        for key in ("mix_topics","description"):
            if source.get(key):
                result[key]=source[key]
        return result
    title, goal, games = theme
    rng = random.Random(digest([week, profile["name"], title]))
    blocks = []
    for group, game in enumerate(games):
        last = 4 if group==1 else 3
        for turn in range(last+1):
            choices = ["clap", "tap", "foot"]
            first = choices[(group + turn) % 3]
            second = rng.choice([key for key in choices if key != first])
            pattern = [first, "rest", first, "rest"] if turn == 0 else [first, second, "rest", first]
            if turn > 1:
                rng.shuffle(pattern)
            beats = [*pattern, *pattern]
            if turn >= 3:
                beats[6] = "rest" if group == 2 else second
            if turn == 0:
                speech = f"{game}! Escute e faça comigo: " + ", ".join(SING[key] for key in dict.fromkeys(pattern) if key != "rest") + "."
            else:
                speech = CALLS[(group + turn) % len(CALLS)]
            block = {"game":game, "round":turn+1, "beats":beats, "bpm":108+group*3+turn, "style":"musical",
                "speech":speech, "response":RESPONSES[(group+turn)%3], "pause":1.1,
                "root":rng.choice([261.63,293.66,329.63]), "seed":rng.randrange(1 << 30),
                "closing":CLOSINGS[(group+turn)%len(CLOSINGS)]}
            if turn == last:
                block["song"] = [game + "!", f"{SING[first].capitalize()}, {SING[first]},",
                                 f"{SING[second].capitalize()} e {SING[first]}!", REFRAIN[group % len(REFRAIN)]]
                block["song_beats"] = [first, second]
            blocks.append(block)
    blocks[0]["speech"] = OPENING + title + ". " + blocks[0]["speech"]
    blocks[0]["intro"] = True
    blocks[-1]["closing"] = "Nossa música terminou. Até a próxima!"
    cuts=[2,10]
    for i in cuts:
        blocks[i]["speech"]=blocks[i]["game"]+"! Escute e faça o eco."
    return {"theme":title, "title":title, "goal":goal, "blocks":blocks, "cuts":cuts,
            "novelty":f"{goal}. Três jogos: "+", ".join(games)+".",
            "profile":profile, "week":week}

