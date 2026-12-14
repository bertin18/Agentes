"""Cenas animadas do canal de explicações curtas.

Cada pergunta é contada em 4 a 7 cenas. A cena tem um trecho da fala, um texto de destaque e uma animação
escolhida do catálogo abaixo (VISUAIS). Tudo é desenhado no próprio PC com o Pillow, sem imagens de terceiros.
O roteirista escolhe o "tipo" e os parâmetros; o que faltar ou vier inválido cai num padrão seguro.
"""
import math
import re

# o Pillow só é carregado na montagem: o servidor e o roteirista leem o catálogo sem ele

ANIM_FPS = 24

# tipo: (descrição para o roteirista, parâmetros aceitos)
VISUAIS = {
    "pergunta": ("cartão com a pergunta ou uma frase forte; bom para abrir ou fechar", {"texto": "frase de até 70 caracteres"}),
    "planeta": ("a Terra girando; 'para' mostra a rotação freando até parar", {"estado": "gira | para"}),
    "velocidade": ("algo disparando em alta velocidade, com linhas de movimento", {"objeto": "pessoa | carro | foguete | ar"}),
    "contador": ("um número grande contando até o valor, com a unidade embaixo", {"valor": "número (ex.: 1600)", "unidade": "texto curto (ex.: km/h na tela)"}),
    "viagem": ("um veículo indo de um astro a outro por uma trajetória", {"veiculo": "carro | foguete", "origem": "rótulo curto", "destino": "rótulo curto"}),
    "comparacao": ("duas ou três barras para comparar valores; cada barra entra quando a fala cita o rótulo dela", {"itens": "lista de {rotulo, valor, unidade}"}),
    "dia_noite": ("céu passando do dia para a noite devagar, com Sol e Lua", {}),
    "corpo": ("silhueta de lado com a coluna; 'estica' afasta as vértebras e a pessoa cresce", {"estado": "normal | estica", "espaco": "true no espaço (sem gravidade)"}),
    "mola": ("uma mola apertada por um peso; 'solta' tira o peso e ela se estica", {"estado": "aperta | solta"}),
    "chat": ("celular com balões de conversa aparecendo um por vez", {"mensagens": "lista de até 3 frases curtas"}),
    "prova": ("folha de prova de múltipla escolha sendo preenchida no chute", {}),
    "onda": ("onda de áudio surgindo; com 'copia' aparece uma segunda onda igual", {"copia": "true | false"}),
    "alerta": ("celular tocando com sinal de alerta, para golpes e avisos", {"texto": "aviso curto"}),
    "circular": ("dedo circulando algo na tela do celular e a busca subindo por cima", {"objeto": "tenis | planta | texto"}),
    "comentario": ("balão de comentário pulsando, para a pergunta final ao público", {"texto": "a pergunta curta"}),
    "calendario": ("folhas de calendário passando com o número de dias", {"valor": "número de dias"}),
}

FONTS = []
REGULAR = []


def setup(fonts, regular=()):
    FONTS[:] = [f for f in fonts if f]
    REGULAR[:] = [f for f in regular if f]


def face(px, bold=True):
    from PIL import ImageFont
    for path in (FONTS if bold else REGULAR+FONTS):
        try:
            return ImageFont.truetype(path, max(8, int(px)))
        except OSError:
            continue
    return ImageFont.load_default(size=max(8, int(px)))


def wi(*values):
    return int(max(*values))


def ease(t):
    t = min(1, max(0, t))
    return t*t*(3-2*t)


def hexrgb(color, plus=0):
    return tuple(min(255, max(0, int(color[i:i+2], 16)+plus)) for i in (1, 3, 5))


def fmt_num(value):
    value = float(value)
    if abs(value) >= 100 or value == int(value):
        return f"{round(value):,}".replace(",", ".")
    return f"{value:.1f}".replace(".", ",")


def fit_lines(draw, text, px, width, max_lines):
    while px > 14:
        font = face(px)
        lines, line = [], ""
        for word in str(text).split():
            test = (line+" "+word).strip()
            if draw.textlength(test, font=font) <= width or not line:
                line = test
            else:
                lines.append(line)
                line = word
        lines.append(line)
        if len(lines) <= max_lines and all(draw.textlength(l, font=font) <= width for l in lines):
            return font, lines
        px -= 3
    return face(14), [str(text)]


# ---------- desenhos ----------

def earth(d, cx, cy, r, phase, accent):
    d.ellipse((cx-r, cy-r, cx+r, cy+r), fill="#2f6fb3")
    blobs = [(0, .35, .5, .28), (1.4, -.1, .42, .36), (2.6, .45, .3, .2), (3.9, -.4, .5, .25), (5.0, .1, .35, .3)]
    for lon, lat, sw, sh in blobs:
        a = lon+phase
        c = math.cos(a)
        if c <= .05:
            continue
        x = cx+r*math.sin(a)*math.cos(lat*1.2)
        y = cy-r*lat
        w = r*sw*c
        d.ellipse((x-w, y-r*sh, x+w, y+r*sh), fill="#53b36b")
    d.ellipse((cx-r, cy-r, cx+r, cy+r), outline="#cfe8ff", width=wi(2, r//30))
    d.line((cx-r, cy, cx+r, cy), fill=accent, width=wi(2, r//25))


def moon(d, cx, cy, r):
    d.ellipse((cx-r, cy-r, cx+r, cy+r), fill="#d9d6cf")
    for dx, dy, k in ((-.3, -.2, .22), (.25, .15, .16), (-.05, .4, .12), (.35, -.35, .1)):
        rr = r*k
        d.ellipse((cx+dx*r-rr, cy+dy*r-rr, cx+dx*r+rr, cy+dy*r+rr), fill="#bdb8ae")


def car(d, x, y, s, color):
    d.rounded_rectangle((x-s, y-s*.35, x+s, y+s*.2), s*.15, fill=color)
    d.polygon([(x-s*.55, y-s*.35), (x-s*.3, y-s*.75), (x+s*.35, y-s*.75), (x+s*.6, y-s*.35)], fill=color)
    d.polygon([(x-s*.42, y-s*.38), (x-s*.24, y-s*.65), (x+s*.02, y-s*.65), (x+s*.02, y-s*.38)], fill="#bfe3ff")
    d.polygon([(x+s*.1, y-s*.38), (x+s*.1, y-s*.65), (x+s*.3, y-s*.65), (x+s*.48, y-s*.38)], fill="#bfe3ff")
    for wx in (-.55, .55):
        d.ellipse((x+wx*s-s*.22, y+s*.0, x+wx*s+s*.22, y+s*.44), fill="#1b1b24")
        d.ellipse((x+wx*s-s*.1, y+s*.12, x+wx*s+s*.1, y+s*.32), fill="#9aa3ad")


def rocket(d, x, y, s, color, angle=0, flame=0):
    def rot(px, py):
        ca, sa = math.cos(angle), math.sin(angle)
        return (x+px*ca-py*sa, y+px*sa+py*ca)
    body = [rot(s, 0), rot(s*.45, -s*.28), rot(-s*.7, -s*.28), rot(-s*.7, s*.28), rot(s*.45, s*.28)]
    d.polygon(body, fill="#f2f2f2")
    d.polygon([rot(s, 0), rot(s*.45, -s*.28), rot(s*.45, s*.28)], fill=color)
    d.polygon([rot(-s*.4, -s*.28), rot(-s*.75, -s*.6), rot(-s*.7, -s*.28)], fill=color)
    d.polygon([rot(-s*.4, s*.28), rot(-s*.75, s*.6), rot(-s*.7, s*.28)], fill=color)
    cx, cy = rot(s*.15, 0)
    d.ellipse((cx-s*.13, cy-s*.13, cx+s*.13, cy+s*.13), fill="#5aa9e6")
    f = s*(.45+.25*flame)
    d.polygon([rot(-s*.7, -s*.18), rot(-s*.7-f, 0), rot(-s*.7, s*.18)], fill="#ffb347")


def person(d, x, y, s, color, run=0):
    d.ellipse((x-s*.22, y-s*1.3, x+s*.22, y-s*.86), fill=color)
    d.line((x, y-s*.86, x, y-s*.1), fill=color, width=wi(3, int(s*.14)))
    sw = math.sin(run)*.5
    for side in (1, -1):
        d.line((x, y-s*.7, x+side*s*.45*math.cos(sw), y-s*.4+side*s*.2*sw), fill=color, width=wi(3, int(s*.11)))
        d.line((x, y-s*.1, x+side*s*.35*math.cos(sw*side), y+s*.55), fill=color, width=wi(3, int(s*.12)))


def phone(d, cx, cy, h, screen="#f5f7fb", shake=0):
    w = h*.5
    cx += shake
    d.rounded_rectangle((cx-w/2, cy-h/2, cx+w/2, cy+h/2), w*.12, fill="#1b1b24")
    d.rounded_rectangle((cx-w/2+w*.06, cy-h/2+w*.12, cx+w/2-w*.06, cy+h/2-w*.12), w*.06, fill=screen)
    return (cx-w/2+w*.06, cy-h/2+w*.12, cx+w/2-w*.06, cy+h/2-w*.12)


def sun(d, cx, cy, r, spin=0):
    for k in range(12):
        a = spin+k*math.pi/6
        d.line((cx+r*1.25*math.cos(a), cy+r*1.25*math.sin(a), cx+r*1.6*math.cos(a), cy+r*1.6*math.sin(a)),
               fill="#ffd166", width=wi(2, int(r*.12)))
    d.ellipse((cx-r, cy-r, cx+r, cy+r), fill="#ffd166")


# ---------- visuais: cada um desenha dentro do quadrado (x0, y0, s) ----------

def v_pergunta(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    text = str(p.get("texto") or "?")
    d.rounded_rectangle((x0+s*.04, y0+s*.18, x0+s*.96, y0+s*.82), s*.06, outline=accent, width=wi(3, int(s*.012)))
    font, lines = fit_lines(d, text, s*.1, s*.82, 4)
    step = font.size*1.2
    top = y0+s*.5-step*(len(lines)-1)/2
    for i, line in enumerate(lines):
        d.text((x0+s/2, top+i*step), line, font=font, anchor="mm", fill=ink)
    q = face(s*.16)
    d.text((x0+s*.9, y0+s*.2), "?", font=q, anchor="mm", fill=accent)


def v_planeta(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    stopping = p.get("estado") == "para"
    speed = 2.2
    # a fase é a integral da velocidade: ao frear, a velocidade cai até zero no meio da cena
    if stopping:
        k = min(1, t/.6)
        phase = speed*(k-k*k/2)*.6*3
    else:
        phase = now*speed*.6
    r = s*.36
    earth(d, x0+s/2, y0+s*.5, r, phase, accent)
    spin = speed*(1-min(1, t/.6)) if stopping else speed
    if spin > .1:
        for k in range(3):
            a0 = 200+k*12
            d.arc((x0+s/2-r*1.18, y0+s*.5-r*1.18, x0+s/2+r*1.18, y0+s*.5+r*1.18), a0+now*40 % 360, a0+40+now*40 % 360,
                  fill=accent, width=wi(3, int(s*.012)))
    if stopping and t > .6:
        f = face(s*.09)
        d.text((x0+s/2, y0+s*.93), "PAROU", font=f, anchor="mm", fill=accent)


def v_velocidade(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    obj = p.get("objeto") or "pessoa"
    for k in range(14):
        y = y0+s*(.15+.05*k)
        off = ((now*2.4+k*.37) % 1)
        x = x0+s*(1.1-off*1.4)
        d.line((x, y, x+s*.25, y), fill=hexrgb(accent, -40) if k % 2 else ink, width=wi(2, int(s*.008)))
    cx = x0+s*(.25+.5*ease(t))
    cy = y0+s*.55+math.sin(now*9)*s*.01
    if obj == "carro":
        car(d, cx, cy, s*.18, accent)
    elif obj == "foguete":
        rocket(d, cx, cy, s*.2, accent, 0, math.sin(now*20))
    elif obj == "ar":
        for k in range(4):
            yy = y0+s*(.35+k*.1)
            pts = [(x0+s*(.1+i*.08), yy+math.sin(now*6+i*.8+k)*s*.03) for i in range(11)]
            d.line(pts, fill=ink if k % 2 else accent, width=wi(3, int(s*.014)))
    else:
        person(d, cx, cy+s*.1, s*.22, ink, now*14)


def v_contador(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    try:
        value = float(p.get("valor") or 0)
    except (TypeError, ValueError):
        value = 0
    shown = value*ease(min(1, t/.7))
    cx, cy = x0+s/2, y0+s*.45
    r = s*.38
    d.arc((cx-r, cy-r, cx+r, cy+r), 0, 360, fill=hexrgb(accent, -90), width=wi(4, int(s*.03)))
    d.arc((cx-r, cy-r, cx+r, cy+r), -90, -90+360*ease(min(1, t/.7)), fill=accent, width=wi(4, int(s*.03)))
    font, lines = fit_lines(d, fmt_num(shown), s*.22, s*.62, 1)
    d.text((cx, cy), lines[0], font=font, anchor="mm", fill=ink)
    unit = str(p.get("unidade") or "")
    if unit:
        font, lines = fit_lines(d, unit, s*.08, s*.85, 2)
        for i, line in enumerate(lines):
            d.text((cx, y0+s*(.9+.09*i)), line, font=font, anchor="mm", fill=accent)


def v_viagem(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    a, b = (x0+s*.15, y0+s*.7), (x0+s*.85, y0+s*.28)
    earth(d, a[0], a[1], s*.12, now*.8, accent)
    moon(d, b[0], b[1], s*.08)
    ctrl = (x0+s*.45, y0+s*.05)
    def at(k):
        return ((1-k)**2*a[0]+2*(1-k)*k*ctrl[0]+k*k*b[0], (1-k)**2*a[1]+2*(1-k)*k*ctrl[1]+k*k*b[1])
    for i in range(0, 40, 2):
        d.line((*at(i/40), *at((i+1)/40)), fill=hexrgb(ink, -60), width=wi(2, int(s*.008)))
    k = .12+.76*ease(t)
    x, y = at(k)
    x2, y2 = at(min(1, k+.01))
    for i in range(int(k*40)):
        d.line((*at(i/40), *at((i+1)/40)), fill=accent, width=wi(3, int(s*.012)))
    if p.get("veiculo") == "foguete":
        rocket(d, x, y, s*.09, accent, math.atan2(y2-y, x2-x), math.sin(now*20))
    else:
        car(d, x, y, s*.08, accent)
    f = face(s*.055)
    d.text((a[0], a[1]+s*.17), str(p.get("origem") or "Terra"), font=f, anchor="mm", fill=ink)
    d.text((b[0], b[1]+s*.13), str(p.get("destino") or "Lua"), font=f, anchor="mm", fill=ink)


def v_comparacao(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    items = [i for i in (p.get("itens") or []) if isinstance(i, dict)][:3] or [{"rotulo": "A", "valor": 1}, {"rotulo": "B", "valor": 2}]
    values = []
    for i in items:
        try:
            values.append(max(0., float(i.get("valor") or 0)))
        except (TypeError, ValueError):
            values.append(0.)
    top = max(values) or 1
    colors = [accent, "#ff8a65", "#9ad0ff"]
    row = s*.8/len(items)
    lf = face(s*.055)
    entries = p.get("_entrada") or [1]*len(items)
    for n, (item, value) in enumerate(zip(items, values)):
        a = entries[n] if n < len(entries) else 1
        if a <= 0:
            continue
        y = y0+s*.12+n*row
        d.text((x0+s*.04, y), str(item.get("rotulo") or ""), font=lf, anchor="lm", fill=rgba(ink, a))
        w = max(s*.03, s*.9*value/top)
        d.rounded_rectangle((x0+s*.04, y+s*.05, x0+s*.04+w, y+s*.05+row*.42), s*.02, fill=rgba(colors[n], a))
        label = (fmt_num(value)+" "+str(item.get("unidade") or "")).strip()
        inside = d.textlength(label, font=lf) < w-s*.04
        lx = x0+s*.06 if inside else x0+s*.06+w
        d.text((lx, y+s*.05+row*.21), label, font=lf, anchor="lm", fill=rgba("#1b1b24" if inside else ink, a))


def v_dia_noite(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    k = (math.sin(t*math.pi*1.2-math.pi/2)+1)/2
    sky = tuple(int(a+(b-a)*k) for a, b in zip((120, 190, 240), (14, 20, 48)))
    d.rounded_rectangle((x0, y0+s*.08, x0+s, y0+s*.92), s*.05, fill=sky)
    sx = x0+s*(.15+.7*t)
    sy = y0+s*(.7-.45*math.sin(t*math.pi))
    if k < .6:
        sun(d, sx, sy, s*.08, now)
    else:
        moon(d, x0+s*(.85-.7*t), sy, s*.07)
        for i in range(18):
            d.ellipse((x0+s*((i*37) % 97)/100-2, y0+s*(.12+((i*53) % 40)/100)-2, x0+s*((i*37) % 97)/100+2,
                       y0+s*(.12+((i*53) % 40)/100)+2), fill="#ffffff")
    d.rectangle((x0, y0+s*.78, x0+s, y0+s*.92), fill="#2d5a3d" if k < .6 else "#16301f")


def v_corpo(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    stretch = ease(t/.8) if p.get("estado") == "estica" else 0
    space = str(p.get("espaco")).lower() in ("true", "1", "sim")
    if space:
        for i in range(24):
            d.ellipse((x0+s*((i*41) % 100)/100-2, y0+s*((i*67) % 100)/100-2, x0+s*((i*41) % 100)/100+2,
                       y0+s*((i*67) % 100)/100+2), fill="#ffffff")
    float_y = math.sin(now*1.5)*s*.02 if space else 0
    cx = x0+s*.45
    base = y0+s*.92+float_y
    gap = s*(.005+.011*stretch)
    vert = s*.036
    hip = base-s*.3
    body = hexrgb(ink, -150)
    for side in (-1, 1):
        d.line((cx+side*s*.04, hip, cx+side*s*.07, base), fill=body, width=wi(6, int(s*.05)))
    y = hip
    for i in range(10):
        y -= vert+gap
    shoulder = y+vert*1.5
    d.rounded_rectangle((cx-s*.11, y-gap, cx+s*.11, hip+s*.02), s*.06, fill=body)
    for side in (-1, 1):
        d.line((cx+side*s*.1, shoulder, cx+side*s*.16, shoulder+s*.22), fill=body, width=wi(5, int(s*.04)))
    y = hip
    for i in range(10):
        d.rounded_rectangle((cx-s*.045, y-vert, cx+s*.045, y), s*.01, fill=accent)
        y -= vert+gap
    d.ellipse((cx-s*.09, y-s*.18, cx+s*.09, y), fill=body)
    top = y-s*.18
    d.line((x0+s*.78, top, x0+s*.9, top), fill=accent, width=wi(3, int(s*.01)))
    d.line((x0+s*.84, top, x0+s*.84, base), fill=hexrgb(ink, -60), width=wi(2, int(s*.006)))
    if not space:
        f = face(s*.05)
        ay = y0+s*.12+((now*.8) % 1)*s*.12
        d.line((x0+s*.15, ay, x0+s*.15, ay+s*.14), fill="#ff8a65", width=wi(3, int(s*.014)))
        d.polygon([(x0+s*.12, ay+s*.13), (x0+s*.18, ay+s*.13), (x0+s*.15, ay+s*.18)], fill="#ff8a65")
        d.text((x0+s*.15, y0+s*.08), "gravidade", font=f, anchor="mm", fill="#ff8a65")


def v_mola(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    release = p.get("estado") == "solta"
    k = ease(t/.6)
    height = s*(.25+.4*k) if release else s*(.6-.3*k)
    base = y0+s*.9
    cx = x0+s/2
    pts = []
    for i in range(13):
        pts.append((cx+(s*.14 if i % 2 else -s*.14) if 0 < i < 12 else cx, base-height*i/12))
    d.line(pts, fill=accent, width=wi(4, int(s*.02)))
    d.rectangle((x0+s*.2, base, x0+s*.8, base+s*.03), fill=ink)
    if not release or k < .99:
        wy = base-height-(s*.5*k if release else 0)
        d.rounded_rectangle((cx-s*.18, wy-s*.16, cx+s*.18, wy), s*.02, fill="#ff8a65")
        d.text((cx, wy-s*.08), "peso", font=face(s*.06), anchor="mm", fill="#1b1b24")


def v_chat(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    msgs = [str(m) for m in (p.get("mensagens") or [])][:3] or ["...", "..."]
    sx0, sy0, sx1, sy1 = phone(d, x0+s/2, y0+s/2, s*.95)
    width = sx1-sx0
    y = sy0+width*.08
    entries = p.get("_entrada") or [1 if t >= n/len(msgs)*.8 else 0 for n in range(len(msgs))]
    for n, m in enumerate(msgs):
        a = entries[n] if n < len(entries) else 1
        if a <= 0:
            break
        mine = n % 2 == 0
        font, lines = fit_lines(d, m, width*.075, width*.7, 3)
        h = font.size*1.25*len(lines)+width*.06
        bw = max(d.textlength(l, font=font) for l in lines)+width*.08
        bx = sx1-width*.05-bw if mine else sx0+width*.05
        d.rounded_rectangle((bx, y, bx+bw, y+h), width*.04, fill=rgba(accent if mine else "#e3e6ee", a))
        for i, l in enumerate(lines):
            d.text((bx+width*.04, y+width*.03+i*font.size*1.25), l, font=font, fill=rgba("#1b1b24", a))
        y += h+width*.04


def v_prova(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    d.rounded_rectangle((x0+s*.1, y0+s*.04, x0+s*.9, y0+s*.96), s*.03, fill="#fbf7ee")
    f = face(s*.05)
    choice = [2, 0, 3, 1, 2]
    for row in range(5):
        y = y0+s*(.15+row*.16)
        d.text((x0+s*.18, y), str(row+1), font=f, anchor="mm", fill="#555")
        for c in range(4):
            x = x0+s*(.32+c*.15)
            r = s*.045
            filled = t > (row+.6)/5.5 and c == choice[row]
            d.ellipse((x-r, y-r, x+r, y+r), outline="#555", width=wi(2, int(s*.006)), fill="#2b2b2b" if filled else None)
            d.text((x, y), "ABCD"[c], font=face(s*.035), anchor="mm", fill="#fbf7ee" if filled else "#555")
    row = min(4, int(t*5.5))
    px = x0+s*(.32+choice[row]*.15)+s*.05
    py = y0+s*(.15+row*.16)-s*.05+math.sin(now*12)*s*.01
    d.line((px, py, px+s*.14, py-s*.14), fill=accent, width=wi(5, int(s*.025)))
    d.polygon([(px-s*.01, py+s*.01), (px+s*.02, py-s*.03), (px-s*.02, py-s*.0)], fill="#1b1b24")


def v_onda(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    copy = str(p.get("copia")).lower() in ("true", "1", "sim")
    bars = 26
    def wave(yc, color, reveal):
        for i in range(bars):
            if i/bars > reveal:
                break
            h = s*.12*(.3+.7*abs(math.sin(i*.9)*math.sin(i*.31+1)))*(1+.15*math.sin(now*10+i))
            x = x0+s*(.08+i*.84/bars)
            d.rounded_rectangle((x, yc-h, x+s*.02, yc+h), s*.01, fill=color)
    wave(y0+s*(.3 if copy else .5), ink, ease(t/.4))
    if copy and t > .35:
        wave(y0+s*.72, accent, ease((t-.35)/.4))
        d.text((x0+s*.5, y0+s*.51), "=", font=face(s*.12), anchor="mm", fill=accent)


def v_alerta(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    shake = math.sin(now*40)*s*.012*(1-t/.25) if t < .25 else 0   # um tremor só na entrada
    sx0, sy0, sx1, sy1 = phone(d, x0+s*.5, y0+s*.48, s*.78, "#2b2f3a", shake)
    for k in range(3):
        r = s*(.42+k*.06+((now*1.5) % 1)*.05)
        d.arc((x0+s*.5-r, y0+s*.48-r, x0+s*.5+r, y0+s*.48+r), -40, 40, fill=accent, width=wi(3, int(s*.01)))
        d.arc((x0+s*.5-r, y0+s*.48-r, x0+s*.5+r, y0+s*.48+r), 140, 220, fill=accent, width=wi(3, int(s*.01)))
    cx, cy, r = (sx0+sx1)/2+shake, sy0+(sy1-sy0)*.35, (sx1-sx0)*.3
    d.polygon([(cx, cy-r), (cx+r, cy+r*.75), (cx-r, cy+r*.75)], fill="#ffcc4d")
    d.text((cx, cy+r*.2), "!", font=face(r*.9), anchor="mm", fill="#1b1b24")
    text = str(p.get("texto") or "")
    if text:
        font, lines = fit_lines(d, text, (sx1-sx0)*.12, (sx1-sx0)*.85, 3)
        for i, l in enumerate(lines):
            d.text(((sx0+sx1)/2+shake, sy0+(sy1-sy0)*.68+i*font.size*1.2), l, font=font, anchor="mm", fill="#ffffff")


def v_circular(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    sx0, sy0, sx1, sy1 = phone(d, x0+s/2, y0+s/2, s*.96, "#cfe3f5")
    w, h = sx1-sx0, sy1-sy0
    cx, cy = (sx0+sx1)/2, sy0+h*.42
    obj = p.get("objeto") or "tenis"
    if obj == "planta":
        d.rectangle((cx-w*.12, cy+h*.04, cx+w*.12, cy+h*.14), fill="#b5651d")
        for a in (-.9, -.4, 0, .4, .9):
            d.ellipse((cx+math.sin(a)*w*.2-w*.07, cy-h*.04-math.cos(a)*h*.06-h*.05, cx+math.sin(a)*w*.2+w*.07,
                       cy-h*.04-math.cos(a)*h*.06+h*.05), fill="#3fa45b")
    elif obj == "texto":
        for i in range(4):
            d.rounded_rectangle((cx-w*.3, cy-h*.08+i*h*.05, cx+w*(.3-.1*(i % 2)), cy-h*.06+i*h*.05), 4, fill="#7a8794")
    else:
        d.rounded_rectangle((cx-w*.25, cy, cx+w*.28, cy+h*.06), h*.02, fill="#f2f2f2")
        d.polygon([(cx-w*.25, cy), (cx-w*.2, cy-h*.07), (cx+w*.05, cy-h*.05), (cx+w*.28, cy+h*.01)], fill="#e8553d")
    k = ease(min(1, t/.45))
    if k > 0:
        rx, ry = w*.36, h*.14
        pts = [(cx+rx*math.cos(-math.pi/2+a/40*2*math.pi*k*1.05), cy+ry*math.sin(-math.pi/2+a/40*2*math.pi*k*1.05)) for a in range(41)]
        d.line(pts, fill="#ffffff", width=wi(4, int(w*.03)), joint="curve")
        fx, fy = pts[-1]
        d.ellipse((fx-w*.05, fy-w*.05, fx+w*.05, fy+w*.05), fill=(255, 220, 190))
    up = ease((t-.5)/.3)
    if up > 0:
        top = sy1-h*.42*up
        d.rounded_rectangle((sx0+w*.03, top, sx1-w*.03, sy1), w*.06, fill="#ffffff")
        if top+h*.09 < sy1:
            d.rounded_rectangle((sx0+w*.1, top+h*.04, sx1-w*.1, top+h*.09), h*.025, outline="#9aa3ad", width=2)
        for i in range(3):
            if top+h*(.19+i*.07) > sy1-h*.02:
                break
            d.rounded_rectangle((sx0+w*.1, top+h*(.14+i*.07), sx0+w*(.3), top+h*(.19+i*.07)), 6, fill=accent)
            d.rounded_rectangle((sx0+w*.35, top+h*(.15+i*.07), sx1-w*.12, top+h*(.17+i*.07)), 4, fill="#c5ccd6")


def v_comentario(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    sc = 1
    cx, cy = x0+s/2, y0+s*.45
    w, h = s*.86*sc, s*.5*sc
    d.rounded_rectangle((cx-w/2, cy-h/2, cx+w/2, cy+h/2), s*.06, fill=accent)
    d.polygon([(cx-w*.2, cy+h/2-2), (cx-w*.32, cy+h/2+s*.12), (cx-w*.02, cy+h/2-2)], fill=accent)
    font, lines = fit_lines(d, str(p.get("texto") or "E você?"), s*.085, w*.86, 3)
    step = font.size*1.2
    for i, l in enumerate(lines):
        d.text((cx, cy-step*(len(lines)-1)/2+i*step), l, font=font, anchor="mm", fill="#1b1b24")
    for i in range(3):
        r = s*.022
        d.ellipse((cx+w*.25+i*s*.06-r, cy+h/2+s*.1-r, cx+w*.25+i*s*.06+r, cy+h/2+s*.1+r),
                  fill=hexrgb(ink, -80))


def v_calendario(img, d, box, p, t, now, accent, ink):
    x0, y0, s = box
    try:
        total = int(float(p.get("valor") or 30))
    except (TypeError, ValueError):
        total = 30
    day = max(1, round(total*ease(min(1, t/.75))))
    cx, cy = x0+s/2, y0+s*.5
    w, h = s*.62, s*.66
    d.rounded_rectangle((cx-w/2, cy-h/2, cx+w/2, cy+h/2), s*.04, fill="#fbf7ee")
    d.rounded_rectangle((cx-w/2, cy-h/2, cx+w/2, cy-h/2+h*.22), s*.04, fill=accent)
    flip = (now*6) % 1
    if t < .75:
        d.polygon([(cx-w/2, cy-h/2+h*.22), (cx+w/2, cy-h/2+h*.22), (cx+w/2-w*.1*flip, cy-h/2+h*.22+h*.6*(1-flip))], fill="#e9e1cf")
    d.text((cx, cy+h*.12), str(day), font=face(h*.42), anchor="mm", fill="#1b1b24")
    d.text((cx, cy-h/2+h*.11), "DIA", font=face(h*.1), anchor="mm", fill="#1b1b24")


DRAW = {name[2:]: fn for name, fn in list(globals().items()) if name.startswith("v_")}


def problems(fala, scenes):
    """O que impede as cenas de virar vídeo: falas que não formam a fala inteira, tipo desconhecido, destaque longo."""
    out = []
    if not isinstance(scenes, list) or not 4 <= len(scenes) <= 7:
        return ["divida a fala em 4 a 7 cenas"]
    joined = " ".join(" ".join(str(sc.get("fala", "")).split()) for sc in scenes if isinstance(sc, dict))
    if joined != " ".join(str(fala).split()):
        out.append("as falas das cenas, juntas e na ordem, precisam formar exatamente a fala")
    for n, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        tipo = (sc.get("visual") or {}).get("tipo")
        if tipo not in VISUAIS:
            out.append(f"cena {n+1}: tipo de visual \"{tipo}\" não existe; use um de: " + ", ".join(VISUAIS))
        if len(str(sc.get("destaque", ""))) > 40:
            out.append(f"cena {n+1}: o destaque tem mais de 40 caracteres")
    return out


def catalog_text():
    return "\n".join(f"- {k}: {desc}." + (" Parâmetros: " + "; ".join(f"{p} ({v})" for p, v in params.items()) if params else "")
                     for k, (desc, params) in VISUAIS.items())


def normalize(scenes):
    """Garante tipos e parâmetros conhecidos; o que vier errado vira um cartão com o destaque."""
    out = []
    for sc in scenes:
        visual = sc.get("visual") if isinstance(sc.get("visual"), dict) else {}
        kind = visual.get("tipo") if visual.get("tipo") in DRAW else "pergunta"
        params = {k: v for k, v in visual.items() if k != "tipo"}
        if kind == "pergunta" and not params.get("texto"):
            params["texto"] = sc.get("destaque") or sc.get("speech", "")[:70]
        out.append({**sc, "visual": {"tipo": kind, **params}})
    return out


# ---------- ritmo das cenas (guia de referência de animação) ----------
# Tudo entra por opacidade, uma coisa por vez, na palavra que a nomeia, e fica até o fim da cena.
WORD_FADE = .15      # cada palavra da legenda
BOX_DELAY = .10      # caixa de destaque, depois da palavra-gatilho
BOX_FADE = .20
ENTER = .40          # entradas em fade (animação na primeira cena, itens da comparação e do chat)
LABEL_FADE = .30     # rótulo (destaque) junto com a animação
DIP_OUT, DIP_HOLD, DIP_IN = .18, .07, .25   # mergulho no preto entre cenas
ACTIVE = 1.6         # tempo em que a animação se mexe a partir da palavra-gatilho; depois fica parada
PUSH_LONG, PUSH_SHORT = .05, .09            # avanço da câmera no plano inteiro


def ease_out(x):
    x = min(1, max(0, x))
    return 1-(1-x)**2


def ease_in(x):
    x = min(1, max(0, x))
    return x*x


def plain(word):
    import unicodedata
    word = unicodedata.normalize("NFKD", str(word).lower())
    return "".join(c for c in word if c.isalnum() and not unicodedata.combining(c))


def word_times(text, start, length):
    """Início estimado de cada palavra da fala, proporcional às letras: [(palavra, segundos)]."""
    words = str(text).split()
    if not words:
        return []
    sizes = [len(w)+1 for w in words]
    total = sum(sizes)
    out, at = [], 0
    for w, size in zip(words, sizes):
        out.append((w, start+length*at/total))
        at += size
    return out


def find_word(words, target, after=0):
    """Índice da primeira palavra da fala que bate com o alvo (sem acento e pontuação), a partir de 'after'."""
    keys = [plain(x) for x in str(target or "").split()]
    keys = [k for k in keys if k]
    if not keys:
        return None
    for i in range(after, len(words)):
        if [plain(w) for w in words[i:i+len(keys)]] == keys:
            return i
    return None


def guess_trigger(words, destaque):
    """Sem 'gatilho' no roteiro, usa a palavra mais longa do destaque (3 letras ou mais) que aparece na fala."""
    found = []
    for k in str(destaque or "").split():
        if len(plain(k)) >= 3:
            i = find_word(words, k)
            if i is not None:
                found.append((-len(plain(k)), i))
    return min(found)[1] if found else None


def timeline(scene, voice_start, voice_length, lo, hi, first, last):
    """Linha do tempo de uma cena: palavras, palavra-gatilho e a entrada de cada item."""
    words = word_times(scene.get("speech", ""), voice_start, voice_length)
    plain_words = [w for w, _ in words]
    key = find_word(plain_words, scene.get("gatilho")) if scene.get("gatilho") else None
    if key is None:
        key = guess_trigger(plain_words, scene.get("destaque"))
    enter = words[key][1] if key is not None else lo
    items = []
    v = scene.get("visual") or {}
    lst = v.get("itens") if v.get("tipo") == "comparacao" else v.get("mensagens") if v.get("tipo") == "chat" else None
    if isinstance(lst, list):
        # cada item entra na própria palavra-gatilho; sem ela, um depois do outro
        prev = enter
        for n, item in enumerate(lst[:3]):
            target = item.get("gatilho") or item.get("rotulo") if isinstance(item, dict) else None
            i = None
            for k in str(target or "").split() if target else []:
                if len(plain(k)) >= 4 and (i := find_word(plain_words, k)) is not None:
                    break
            at = words[i][1] if i is not None else (enter if n == 0 else prev+.7)
            at = max(at, prev+(.35 if n else 0))   # nunca duas entradas juntas
            items.append(at)
            prev = at
    return {"lo": lo, "hi": hi, "words": words, "key": key, "enter": enter, "items": items,
            "first": first, "last": last}


def chunks_of(words, size=6):
    """Frases curtas da legenda: até 'size' palavras, quebrando na pontuação."""
    out, cur = [], []
    for i, (w, _) in enumerate(words):
        cur.append(i)
        if len(cur) >= size or re.search(r"[.!?:;,]$", w) and len(cur) >= 3:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def dip(now, tl):
    """Brilho da cena (1 normal, 0 preto) no mergulho entre cenas. Devolve (brilho, saindo)."""
    half = DIP_HOLD/2
    if not tl["last"]:
        x = (now-(tl["hi"]-half-DIP_OUT))/DIP_OUT
        if x > 0:
            return (1-ease_in(x) if now < tl["hi"]-half else 0.), True
    if not tl["first"]:
        x = (now-(tl["lo"]+half))/DIP_IN
        if x < 1:
            return (ease_out(x) if now >= tl["lo"]+half else 0.), False
    return 1., False


def rgba(color, alpha):
    c = hexrgb(color) if isinstance(color, str) else tuple(color[:3])
    return (*c, int(255*min(1, max(0, alpha))))


def fade_layer(layer, alpha):
    if alpha < 1:
        a = layer.getchannel("A").point(lambda v: int(v*alpha))
        layer.putalpha(a)
    return layer


# ---------- quadro completo ----------

def frame(size, block, scene, now, tl, progress, colors):
    """Um quadro: fundo, animação da cena (com câmera lenta), rótulo, legenda palavra a palavra e barra de progresso."""
    from PIL import Image, ImageDraw
    bg, accent = colors
    ink = "#fffaf0"
    w, h = size
    img = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    # fundo parado: o movimento fica com a câmera
    glow = hexrgb(bg, 14)
    d.ellipse((w*.5-w*.7, h*.3-w*.7, w*.5+w*.7, h*.3+w*.7), fill=glow)
    d.ellipse((w*.5-w*.45, h*.3-w*.45, w*.5+w*.45, h*.3+w*.45), fill=hexrgb(bg, 22))
    portrait = h > w
    tag = str(block.get("pillar") or "").upper()
    small = face(min(w, h)*.04)
    if tag:
        tw = d.textlength(tag, font=small)
        tx, ty = w*.06, h*(.055 if portrait else .08)
        d.rounded_rectangle((tx-12, ty-small.size*.8, tx+tw+12, ty+small.size*.8), 14, fill=accent)
        d.text((tx, ty), tag, font=small, anchor="lm", fill=bg)
    if portrait:
        box = (w*.08, h*.29, w*.84)
        cap = (w/2, h*.16, w*.86)
        label = (w/2, h*.29+w*.84+h*.07, w*.86)
    else:
        box = (w*.06, h*.16, h*.7)
        cap = (w*.06+h*.7+(w-(w*.06+h*.7))/2, h*.38, w-(w*.06+h*.7)-w*.06)
        label = (cap[0], h*.62, cap[2])
    lo, hi = tl["lo"], tl["hi"]
    # câmera: um avanço linear e contínuo pelo plano inteiro, mais rápido em planos curtos
    push = PUSH_LONG if hi-lo >= 3 else PUSH_SHORT
    zoom = 1+push*min(1, max(0, (now-lo)/max(.01, hi-lo)))
    x0, y0, s = box
    cbox = (x0+s/2-s*zoom/2, y0+s/2-s*zoom/2, s*zoom)
    # a animação já está na cena quando ela clareia; o movimento dela começa na palavra-gatilho
    shown = ease_out((now-lo)/ENTER) if tl["first"] else 1.
    if shown > 0:
        t = min(1, max(0, (now-tl["enter"])/ACTIVE))
        params = dict(scene["visual"])
        if tl["items"]:
            params["_entrada"] = [ease_out((now-at)/ENTER) if now >= at else 0 for at in tl["items"]]
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        try:
            DRAW[scene["visual"]["tipo"]](layer, ld, cbox, params, t, now, accent, ink)
        except Exception:
            layer = Image.new("RGBA", size, (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            v_pergunta(layer, ld, cbox, {"texto": scene.get("destaque") or block["game"]}, t, now, accent, ink)
        img.paste(fade_layer(layer, shown), (0, 0), layer)
        d = ImageDraw.Draw(img)
    text = str(scene.get("destaque") or "").strip()
    if text and now >= tl["enter"]:
        a = ease_out((now-tl["enter"])/LABEL_FADE)
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        font, lines = fit_lines(ld, text.upper(), min(w, h)*(.06 if portrait else .05), label[2], 2)
        step = font.size*1.2
        for i, l in enumerate(lines):
            ld.text((label[0], label[1]-step*(len(lines)-1)/2+i*step), l, font=font, anchor="mm", fill=accent)
        img.paste(fade_layer(layer, a), (0, 0), layer)
        d = ImageDraw.Draw(img)
    d.rectangle((0, h-8, w*progress, h), fill=accent)
    bright, leaving = dip(now, tl)
    if bright < 1:
        img = Image.blend(Image.new("RGB", size, (0, 0, 0)), img, bright)
    # a legenda sai junto com o mergulho, mas a primeira palavra da cena nova já entra no preto
    caption(img, tl, now, cap, portrait, accent, ink, bright if leaving else 1)
    return img


def caption(img, tl, now, cap, portrait, accent, ink, alpha):
    """Legenda no alto, palavra por palavra: cada uma nasce em fade e a linha se recentraliza."""
    from PIL import Image, ImageDraw
    words = tl["words"]
    started = [i for i, (_, at) in enumerate(words) if at <= now]
    if not started or alpha <= 0:
        return
    chunk = next(c for c in chunks_of(words) if started[-1] in c)
    visible = [i for i in chunk if words[i][1] <= now]
    w, h = img.size
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    px = min(w, h)*(.064 if portrait else .05)
    regular, bold = face(px, bold=False), face(px)
    space = d.textlength(" ", font=regular)
    fonts = [bold if i == tl["key"] else regular for i in visible]
    widths = [d.textlength(words[i][0], font=f) for i, f in zip(visible, fonts)]
    # quebra em até duas linhas, cada uma centralizada só com as palavras que já entraram
    lines, cur, cw = [], [], 0
    for n, wd in enumerate(widths):
        if cur and cw+space+wd > cap[2]:
            lines.append(cur)
            cur, cw = [], 0
        cw += (space if cur else 0)+wd
        cur.append(n)
    lines.append(cur)
    step = px*1.35
    top = cap[1]-step*(len(lines)-1)/2
    for row, line in enumerate(lines):
        total = sum(widths[n] for n in line)+space*(len(line)-1)
        x = cap[0]-total/2
        y = top+row*step
        for n in line:
            i = visible[n]
            at = words[i][1]
            a = ease_out((now-at)/WORD_FADE)*alpha
            if i == tl["key"] and now >= at+BOX_DELAY:
                b = ease_out((now-at-BOX_DELAY)/BOX_FADE)*alpha
                pad = px*.18
                d.rectangle((x-pad, y-px*.68, x+widths[n]+pad, y+px*.62), outline=rgba(accent, b), width=wi(2, int(px*.08)))
            d.text((x, y), words[i][0], font=fonts[n], anchor="lm", fill=rgba(ink, a),
                   stroke_width=wi(1, int(px*.06)), stroke_fill=(0, 0, 0, int(160*a)))
            x += widths[n]+space
    img.paste(layer, (0, 0), layer)
