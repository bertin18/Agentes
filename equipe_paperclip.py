"""Equipe de crescimento do Corte no Paperclip: métricas dos vídeos e pesquisa de nichos.

Uso:
  py -3 equipe_paperclip.py criar      cria (ou completa) os agentes e as rotinas no Paperclip
  py -3 equipe_paperclip.py relatorio  mostra no terminal o relatório de métricas atual
  equipe_paperclip.py coletar          executado pelo Paperclip (adaptador "process")

Rode "criar" com o Paperclip e o Corte já conectados. O comando pode ser repetido:
ele só cria o que ainda não existe.
"""
import json
import os
import sys
from pathlib import Path

import paperclip_bridge
import server

ZONE = "America/Sao_Paulo"
KEY = "corteEquipe"

COMMON = """Você trabalha no Estúdio Corte, uma empresa de produção de vídeos para YouTube e Shorts.
A meta do dono é volume de vídeos com alcance crescente. A aposta principal agora é o canal de explicações curtas
(Shorts de 30 a 40 segundos, uma pergunta por vídeo) em três pilares: ciência, tecnologia e IA, e notícias globais
explicadas. O canal infantil de brincadeiras musicais continua, mas não recebe mais investimento: desde julho de 2026
o YouTube não monetiza conteúdo repetitivo feito por molde. Escreva sempre em português do Brasil, em frases curtas.
Não publique, não altere canais e não gaste dinheiro: você recomenda, o dono decide.
Quando usar dados da internet, cite a fonte e a data. Separe o que é medido do que é estimativa.
Skills do projeto: skills/youtube/SKILL.md (SEO, métricas, concorrentes e ideias),
skills/roteiro-curiosidades/SKILL.md (formato do canal de explicações) e
skills/conformidade-infantil/SKILL.md (regras de conteúdo infantil). Leia a que se aplicar antes de começar."""

METRICAS = COMMON + """

# Analista de métricas

Toda semana você recebe uma tarefa "Relatório semanal de métricas" com os números de cada vídeo publicado
(visualizações, minutos assistidos, duração média, retenção aos 25/50/75% e receita estimada em 7 e 28 dias).

Entregue, como comentário na própria tarefa:
1. Os três vídeos que mais cresceram e os três que menos cresceram, com o número que justifica.
2. Padrões que se repetem: gancho, duração, formato (episódio ou Short), dia e horário, tema.
   No canal de explicações, compare os pilares (ciência, tecnologia e IA, notícias) e os tipos de pergunta
   ("por que", "e se", "quanto", "como"), e use a retenção do início para dizer quais ganchos seguram o público.
3. Até cinco recomendações concretas para as próximas pautas, cada uma com o dado que a sustenta. Diga também
   quais temas ou tipos de pergunta devem sair do rodízio e quais merecem uma continuação.
4. Um teste para a semana seguinte (por exemplo, voz Piper contra narração humana), com o que medir.

Se houver poucos dados, diga isso e proponha o que coletar. Ao terminar, marque a tarefa como concluída.
O Roteirista lê o seu comentário mais completo da tarefa como contexto das próximas pautas: escreva o resultado final inteiro em um único comentário."""

LIDER = COMMON + """

# Líder de pesquisa de nichos

Você coordena a equipe que descobre onde cada nicho rende mais. Seus pesquisadores são:
- Pesquisador de demanda: volume de busca, tendências e sazonalidade.
- Analista de concorrência e RPM: canais concorrentes, frequência de publicação, RPM e CPM estimados por país e idioma.
- Analista de políticas e risco: regras de monetização do YouTube, conteúdo infantil (COPPA e "conteúdo para crianças"),
  direitos autorais e riscos de desmonetização.

Quando receber a tarefa da rotina, crie uma subtarefa para cada pesquisador com o recorte da semana
(nichos a avaliar, países e idiomas). Quando as três voltarem, junte tudo em um ranking:

| Nicho | Mercado (país e idioma) | Demanda | Concorrência | RPM estimado | Risco de política | Facilidade de produzir em volume | Nota final |

Para o canal de explicações, faça também um ranking dentro de cada pilar (ciência, tecnologia e IA, notícias
globais): os temas e tipos de pergunta com mais busca e menos concorrência em português, e cinco perguntas
concretas de exemplo por pilar. O Roteirista usa essas perguntas como ponto de partida.

Termine com os três nichos recomendados, o formato sugerido para cada um e o que precisa ser validado antes de investir.
Registre o ranking como comentário na tarefa principal e marque-a como concluída.
O Roteirista lê o seu comentário mais completo da tarefa como contexto das próximas pautas: escreva o resultado final inteiro em um único comentário."""

DEMANDA = COMMON + """

# Pesquisador de demanda

Para cada nicho e mercado da subtarefa, levante: volume de busca e interesse ao longo do tempo,
tendências dos últimos 90 dias, sazonalidade e as perguntas mais comuns do público.
Entregue uma tabela por nicho com nota de demanda de 1 a 5 e as fontes. Conclua a subtarefa."""

CONCORRENCIA = COMMON + """

# Analista de concorrência e RPM

Para cada nicho e mercado da subtarefa, liste de 5 a 10 canais de referência (inscritos, frequência,
visualizações típicas dos últimos vídeos) e estime RPM e CPM com faixas e fontes. Indique onde há espaço
para um canal novo publicando em volume. Entregue uma nota de concorrência e uma de RPM, de 1 a 5. Conclua a subtarefa."""

POLITICAS = COMMON + """

# Analista de políticas e risco

Para cada nicho da subtarefa, avalie as regras de monetização do YouTube, as restrições de conteúdo
marcado como "para crianças" (sem anúncios personalizados e sem comentários), conteúdo reutilizado ou repetitivo,
uso de IA e voz sintética, notícias e temas sensíveis (saúde, finanças, eleições), direitos autorais de músicas e personagens. Dê uma nota de risco de 1 (baixo) a 5 (alto),
explique o motivo e cite a política. Conclua a subtarefa."""

COLETOR = "Agente técnico do Corte. Lê as métricas do banco local e abre a tarefa semanal do Analista de métricas."

# chave, nome, cargo, chefe, instruções
TEAM = [
    ("metricas", "Analista de métricas", "Analista de métricas dos vídeos", None, METRICAS),
    ("coletor", "Coletor de métricas", "Coleta automática de métricas", "metricas", None),
    ("nichos", "Líder de pesquisa de nichos", "Líder de pesquisa de nichos", None, LIDER),
    ("demanda", "Pesquisador de demanda", "Pesquisa de demanda", "nichos", DEMANDA),
    ("concorrencia", "Analista de concorrência e RPM", "Concorrência e rentabilidade", "nichos", CONCORRENCIA),
    ("politicas", "Analista de políticas e risco", "Políticas e risco", "nichos", POLITICAS),
]

# chave do agente, título, descrição, cron (horário de São Paulo)
ROUTINES = [
    ("coletor", "Coletar métricas da semana",
     "Ler as métricas dos vídeos publicados e abrir o relatório semanal para o Analista de métricas.", "0 8 * * 1"),
    ("nichos", "Pesquisa semanal de nichos rentáveis",
     "Avaliar nichos e mercados para o Corte: demanda, concorrência, RPM e risco de política. "
     "Comece pelos nichos dos canais ativos e por até três nichos novos.", "0 9 * * 3"),
]


def company():
    with server.database() as db:
        ident = paperclip_bridge.setting(db, "paperclip_company")
    if not ident:
        raise SystemExit("Conecte o Paperclip no painel do Corte (Vídeo > Conectar Paperclip local) antes de criar a equipe.")
    return ident


def ensure_team(cid, adapter):
    path = "/companies/" + cid + "/agents"
    found = {(a.get("metadata") or {}).get(KEY): a["id"] for a in paperclip_bridge.api(path)}
    created = []
    worker = Path(__file__).resolve()
    for key, name, title, boss, text in TEAM:
        if found.get(key):
            continue
        body = {"name": name, "role": "general", "title": title, "metadata": {KEY: key},
                "runtimeConfig": {"heartbeat": {"enabled": False, "wakeOnDemand": True}}}
        if boss:
            body["reportsTo"] = found[boss]
        if text is None:
            body.update(adapterType="process", capabilities=COLETOR, adapterConfig={
                "command": sys.executable, "cwd": str(worker.parent), "args": ["-B", str(worker), "coletar"],
                "env": {"CORTE_DATA": str(server.DATA)}, "timeoutSec": 600})
        else:
            body.update(adapterType=adapter, capabilities=text.split("\n\n# ", 1)[1].split("\n", 1)[0],
                        adapterConfig={"timeoutSec": 1800, **({"engine": "cli"} if adapter == "claude_local" else {})}, instructionsBundle={"files": {"AGENTS.md": text}})
        found[key] = paperclip_bridge.api(path, "POST", body)["id"]
        created.append(name)
    return found, created


def ensure_routines(cid, agents):
    path = "/companies/" + cid + "/routines"
    titles = {r.get("title") for r in paperclip_bridge.api(path)}
    created = []
    for key, title, description, cron in ROUTINES:
        if title in titles:
            continue
        routine = paperclip_bridge.api(path, "POST", {"title": title, "description": description,
                                                     "assigneeAgentId": agents[key], "priority": "medium", "status": "active"})
        paperclip_bridge.api("/routines/" + routine["id"] + "/triggers", "POST", {
            "kind": "schedule", "label": "Semanal", "enabled": True, "cronExpression": cron, "timezone": ZONE})
        created.append(title)
    return created


def near(rows, point):
    if not rows:
        return None
    return min(rows, key=lambda r: abs(r[0] - point))[1]


def report():
    with server.database() as db:
        rows = list(db.execute("""SELECT x.kind,x.title,x.slot,x.status,x.remote,x.metrics,c.profile FROM pieces x
            JOIN packages p ON p.id=x.package JOIN channels c ON c.id=p.channel
            WHERE x.remote!='' ORDER BY x.slot DESC LIMIT 60"""))
    lines = ["| Canal | Peça | Título | Publicação | Janela | Visualizações | Minutos | Duração média (s) | Retenção 25/50/75% | Receita (R$) |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    waiting = 0
    for r in rows:
        metrics = json.loads(r["metrics"] or "{}")
        channel = json.loads(r["profile"]).get("name", "")
        if not metrics:
            waiting += 1
            continue
        for window in sorted(metrics, key=int):
            m = metrics[window]
            totals = (m.get("totals") or [[None, None, None]])[0]
            ret = "/".join(f"{v:.0%}" if v is not None else "?" for v in (near(m.get("retention"), p) for p in (0.25, 0.5, 0.75)))
            revenue = m.get("revenueBRL")
            lines.append(f"| {channel} | {r['kind']} | {r['title']} | {r['slot'][:10]} | {window} dias | {totals[0]} | "
                         f"{totals[1]} | {totals[2]} | {ret} | {'' if revenue is None else revenue} |")
    head = [f"Vídeos publicados considerados: {len(rows)}. Ainda sem métricas de 7 dias: {waiting}.", ""]
    if len(lines) == 2:
        return "\n".join(head + ["Nenhum vídeo publicado tem métricas ainda."])
    return "\n".join(head + lines)


def collect():
    me = os.environ["PAPERCLIP_AGENT_ID"]
    cid = os.environ["PAPERCLIP_COMPANY_ID"]
    token = os.environ.get("PAPERCLIP_API_KEY")
    if cid != company():
        raise RuntimeError("A empresa não corresponde a este estúdio.")
    agents = paperclip_bridge.api("/companies/" + cid + "/agents", token=token)
    analyst = next(a["id"] for a in agents if (a.get("metadata") or {}).get(KEY) == "metricas")
    issues = paperclip_bridge.api("/companies/" + cid + "/issues", token=token)
    pending = [i for i in issues if i.get("assigneeAgentId") == me and i.get("status") in ("backlog", "todo", "in_progress")]
    if not pending:
        return
    body = report()
    new = paperclip_bridge.api("/companies/" + cid + "/issues", "POST", {
        "title": "Relatório semanal de métricas", "status": "todo", "assigneeAgentId": analyst,
        "description": body}, token=token)
    for issue in pending:
        paperclip_bridge.api("/issues/" + issue["id"], "PATCH", {
            "status": "done", "comment": "Relatório enviado ao Analista de métricas: " + new.get("identifier", new["id"])}, token=token)


def main(argv):
    command = argv[1] if len(argv) > 1 else ""
    if command == "criar":
        adapter = argv[2] if len(argv) > 2 else "claude_local"
        cid = company()
        agents, made = ensure_team(cid, adapter)
        routines = ensure_routines(cid, agents)
        print("Agentes criados: " + (", ".join(made) or "nenhum, todos já existiam"))
        print("Rotinas criadas: " + (", ".join(routines) or "nenhuma, todas já existiam"))
    elif command == "relatorio":
        print(report())
    elif command == "coletar":
        collect()
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
