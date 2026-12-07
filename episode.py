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


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def choose(profile,previous):
    used = [item["theme"] for item in previous]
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
    return {"theme":title,"title":title,"novelty":goal,"week":week,"profile":profile,
            "previous":[{"theme":p["theme"]} for p in previous]}


def plan(profile, previous, week, idea=None):
    """idea=(título, objetivo, [três jogos]) substitui o tema do catálogo fixo no formato de ritmos."""
    theme=idea or choose(profile,previous)
    if profile.get("format")=="narrado":
        source=theme
        blocks=[{"type":"narrado","game":b["heading"],"speech":b["speech"],"pause":1.5,
                 "round":i+1} for i,b in enumerate(source["blocks"])]
        return {"theme":source["title"],"title":source["title"],"goal":source["goal"],"blocks":blocks,
                "cuts":source["cuts"],"novelty":source["goal"],"reference":source["reference"],
                "profile":{k:v for k,v in profile.items() if k!="catalog"},"week":week}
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

