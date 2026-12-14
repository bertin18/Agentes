"""Padrões de vídeos virais aprendidos pelo aprendiz, como contexto do roteirista.

O aprendiz (pasta aprendiz/) analisa vídeos em alta do TikTok e grava uma ficha JSON por vídeo no próprio SQLite.
Este módulo só lê esse banco, sem dependências além da biblioteca padrão, e resume o que se repete nos vídeos
com mais visualizações: tipos de gancho, formatos, ritmo de cortes e padrões de estrutura reutilizáveis.
O resumo fala de estrutura, nunca de conteúdo, para o roteirista não copiar temas, personagens ou marcas.

Banco: variável CORTE_APRENDIZ_DB ou, por padrão, aprendiz/dados/aprendiz.sqlite ao lado da pasta dados do Corte.
Fichas marcadas como "erro" na revisão manual do aprendiz e fichas simuladas ficam de fora.
"""
import json
import os
import sqlite3
import statistics
from collections import Counter
from pathlib import Path

import server as studio

LABEL = "Padrões de vídeos virais (aprendiz)"
TOP = 60          # fichas consideradas, das mais vistas para as menos vistas
POR_NICHO = 25    # no máximo isto por nicho, para um nicho antigo não esconder o novo
POR_NICHO_CANAL = 45  # o nicho do canal pode usar mais fichas: cada sessão nova do aprendiz entra no contexto
NICHO_DO_CANAL = "ciencia e tecnologia"  # nicho atual do canal: seus padrões aparecem primeiro (CORTE_APRENDIZ_NICHO muda)
PATTERNS = 12     # padrões de estrutura citados no resumo

GANCHOS = {
    "pergunta": "pergunta", "afirmacao_polemica": "afirmação polêmica", "promessa_resultado": "promessa de resultado",
    "curiosidade_aberta": "curiosidade aberta", "antes_e_depois": "antes e depois", "erro_comum": "erro comum",
    "lista_numerada": "lista numerada", "historia_pessoal": "história pessoal",
    "demonstracao_visual": "demonstração visual", "tendencia_ou_meme": "tendência ou meme", "outro": "outro",
}
FORMATOS = {
    "tutorial": "tutorial", "lista": "lista", "historia": "história", "opiniao": "opinião", "reacao": "reação",
    "antes_depois": "antes e depois", "pov_esquete": "POV ou esquete", "bastidores": "bastidores", "review": "review",
    "desafio_trend": "desafio ou trend", "outro": "outro",
}


def path():
    custom = os.environ.get("CORTE_APRENDIZ_DB")
    return Path(custom) if custom else studio.DATA.parent / "aprendiz" / "dados" / "aprendiz.sqlite"


def fichas(limit=TOP):
    """Fichas válidas, das mais vistas para as menos vistas. Lista vazia sem banco ou com banco ilegível."""
    db_file = path()
    if not db_file.is_file():
        return []
    try:
        con = sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            rows = con.execute("""SELECT ficha FROM fichas WHERE COALESCE(modelo,'')!='simulado'
                                  AND COALESCE(revisao,'')!='erro'""").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []
    result = []
    for (raw,) in rows:
        try:
            ficha = json.loads(raw)
            ficha["analise"], ficha["medidas"]
        except (ValueError, TypeError, KeyError):
            continue
        result.append(ficha)
    result.sort(key=lambda f: (f.get("metricas") or {}).get("views") or 0, reverse=True)
    contagem, kept = Counter(), []
    for f in result:  # os mais vistos de cada nicho; os de games continuam acumulando, sem tomar o lugar dos novos
        nicho = f.get("nicho") or ""
        if contagem[nicho] < (POR_NICHO_CANAL if nicho.strip().lower() == _nicho_do_canal() else POR_NICHO):
            contagem[nicho] += 1
            kept.append(f)
    return kept[:limit]


def _nicho_do_canal():
    return (os.environ.get("CORTE_APRENDIZ_NICHO") or NICHO_DO_CANAL).strip().lower()


def _intercalar(items):
    """Fichas (já das mais vistas para as menos vistas) alternando entre nichos, o do canal primeiro."""
    grupos = {}
    for f in items:
        grupos.setdefault(f.get("nicho") or "", []).append(f)
    ordem = sorted(grupos, key=lambda n: (n.strip().lower() != _nicho_do_canal(), n))
    result = []
    for i in range(max(map(len, grupos.values()), default=0)):
        result += [grupos[n][i] for n in ordem if i < len(grupos[n])]
    return result


def _median(values):
    values = [v for v in values if isinstance(v, (int, float))]
    return statistics.median(values) if values else None


def _share(items, total):
    return ", ".join(f"{name} ({count}/{total})" for name, count in items)


def _number(value, unit=""):
    return "sem dado" if value is None else f"{value:.1f}".replace(".", ",") + unit


def summary(items):
    """Texto em português para o prompt do roteirista, a partir das fichas."""
    total = len(items)
    analises = [f["analise"] for f in items]
    medidas = [f["medidas"] for f in items]
    ganchos = Counter(GANCHOS.get(a.get("gancho", {}).get("tipo"), "outro") for a in analises).most_common(5)
    formatos = Counter(FORMATOS.get((a.get("estrutura") or {}).get("formato"), "outro") for a in analises).most_common(5)
    nichos = sorted({f.get("nicho") for f in items if f.get("nicho")})
    payoff = sum(bool((a.get("estrutura") or {}).get("tem_payoff_no_final")) for a in analises)
    loop = sum(bool((a.get("estrutura") or {}).get("loop")) for a in analises)
    texto = sum(bool((a.get("texto_na_tela") or {}).get("presente")) for a in analises)
    seen, patterns = set(), []
    for a in (f["analise"] for f in _intercalar(items)):  # alterna entre nichos, o do canal primeiro
        for p in a.get("padroes_reutilizaveis") or []:
            key = p.strip().lower() if isinstance(p, str) else ""
            if key and key not in seen:
                seen.add(key)
                patterns.append(p.strip())
    hooks = [a["gancho"]["por_que_prende"].strip() for a in (f["analise"] for f in _intercalar(items))
             if isinstance(a.get("gancho"), dict) and str(a["gancho"].get("por_que_prende", "")).strip()][:5]
    lines = [
        f"Resumo de {total} vídeos em alta analisados pelo aprendiz" + (f" (nichos: {', '.join(nichos)})" if nichos else "") + ".",
        "Use como referência de estrutura e ritmo, adaptando ao formato e ao público do canal. Não copie temas, "
        "falas, personagens, marcas ou músicas desses vídeos. Se usar um padrão, cite-o em \"recomendacoes_usadas\".",
        *([f"Nicho do canal: {_nicho_do_canal()}; os padrões desse nicho vêm primeiro, os dos outros nichos são só apoio."]
          if len(nichos) > 1 else []),
        "",
        f"- Tipos de gancho mais comuns: {_share(ganchos, total)}.",
        f"- Formatos mais comuns: {_share(formatos, total)}.",
        f"- Duração mediana: {_number(_median(m.get('duracao_s') for m in medidas), ' s')}; "
        f"primeiro corte em {_number(_median(m.get('primeiro_corte_s') for m in medidas), ' s')}; "
        f"{_number(_median(m.get('cortes_por_minuto') for m in medidas))} cortes por minuto; "
        f"{_number(_median(m.get('palavras_por_minuto') for m in medidas))} palavras por minuto na fala.",
        f"- Têm recompensa no final: {payoff}/{total}; final que emenda com o início: {loop}/{total}; "
        f"texto na tela: {texto}/{total}.",
    ]
    if hooks:
        lines += ["", "Por que os ganchos prendem (nicho do canal primeiro):"] + [f"- {h}" for h in hooks]
    if patterns:
        lines += ["", "Padrões de estrutura reutilizáveis (nicho do canal primeiro):"] + [f"- {p}" for p in patterns[:PATTERNS]]
    return "\n".join(lines)


def latest():
    """Mesmo formato de contexto.latest(): {"label", "body", "stamp"}, ou None sem fichas."""
    items = fichas()
    if not items:
        return None
    try:
        stamp = int(path().stat().st_mtime)
    except OSError:
        stamp = 0
    return {"label": f"{len(items)} vídeos", "body": summary(items), "stamp": stamp}
