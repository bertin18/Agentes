---
name: roteiro-curiosidades
description: Escrever, revisar ou ajustar a pauta semanal do canal de explicações curtas (ciência, tecnologia e IA, notícias globais) do Corte.
---

# Roteiro do canal de explicações curtas

O pacote semanal tem de 6 a 8 perguntas. Cada pergunta é um bloco narrado que vira um Short de 30 a 40 segundos; o episódio da semana junta todas em sequência. Duas perguntas (`cuts`) são publicadas como Shorts.

## Pauta da semana

`episode.mix` escolhe um tema por pilar, em rodízio, sem repetir o tema da semana anterior:

- Ciência (3 perguntas): espaço, corpo humano, "e se…", planeta Terra, física do dia a dia, animais.
- Tecnologia e IA (2): inteligência artificial, como funciona, futuro próximo.
- Notícias globais (2): a notícia da semana explicada ou ciência e tecnologia na notícia. Antes do roteiro, `roteirista_ia.research_news` pesquisa as notícias dos últimos 7 dias na web; o roteiro só usa fatos dessa pesquisa.

## Cada pergunta

- Pergunta concreta e visual, que alguém buscaria ou mandaria para um amigo. Nada vago, nada já usado (o roteirista recebe as perguntas das semanas anteriores).
- Gancho de até 12 palavras abrindo a fala. Proibido abrir com "Você sabia", "Neste vídeo", "Olá" ou "Hoje vamos".
- Fala de 380 a 500 caracteres: gancho, resposta em dois ou três passos com uma comparação do dia a dia, virada com um detalhe extra e uma pergunta curta para os comentários.
- Escrita para voz sintética: unidades e números por extenso, sem siglas, símbolos ou parênteses.
- `claims`: cada fato com a fonte. `image`: a cena que aparece na tela.

## Qualidade e checagem

`roteirista_ia.review` confere as regras acima e devolve ao modelo, uma vez, a lista do que corrigir. Depois, `roteirista_ia.check` confere os fatos na web; o que vier "errado" é reescrito uma vez e checado de novo. O resultado aparece em **Checagem de fatos** no painel do pacote e segue na tarefa do produtor. Defina `CORTE_CHECAGEM=0` para desligar a checagem.

## Limites

Sem conselho médico, financeiro ou jurídico. Notícias sem opinião, sem tomar partido e sem foco em mortes, violência ou eleições. Pessoas reais só como parte factual de uma notícia. Não é conteúdo para crianças (`kids: false`).
