# Corte · Empresa de agentes

Painel local de produção para YouTube e Shorts, com roteiro, revisão e montagem. Filtre a fila por formato e etapa ou abra a biblioteca para consultar as produções anteriores. Requer Python 3.9 ou superior e Chrome ou Edge atual. O servidor usa apenas a biblioteca padrão do Python.

## Abrir

Extraia o ZIP em uma pasta onde você possa gravar arquivos. No Windows, dê dois cliques em **Iniciar.cmd**. No Ubuntu, abra o terminal nessa pasta e execute `python3 server.py --open`. Endereço padrão: `http://127.0.0.1:8765`. No Windows, também é possível usar `py -3 server.py --open`. Mantenha o terminal aberto enquanto usa o estúdio. Ctrl+C encerra o servidor.

## Primeira produção

1. No **Painel**, escolha **Criar vídeo** para YouTube horizontal ou **Criar Short** para o formato vertical. Escolha 12, 20 ou 30 segundos. O briefing tem um campo opcional para referências. Ao indicar um link, descreva o trecho relevante para o roteirista.
2. Escreva o gancho no campo de tema. No molde local, a primeira linha das notas vira o contexto e as linhas seguintes viram a revelação. Use frases curtas. O molde limita cada cena a 135 caracteres. É possível selecionar uma foto para usar como fundo.
3. Abra a produção, revise as quatro cenas e clique em **Aprovar e montar**. Mantenha a aba visível durante a exportação. Se fechar a aba, a sessão de montagem expira em até 75 segundos e o roteiro volta para revisão.
4. Veja o resultado e baixe o arquivo. A saída é um vídeo silencioso com texto animado em 1280 × 720 para YouTube ou 720 × 1280 para Shorts, Reels e TikTok. O navegador dá preferência a MP4 e usa WebM quando o codificador MP4 estiver indisponível.

Exemplo de briefing para um vídeo sobre montagem:

- **Tema** · Como criar suspense com dois planos?
- **Primeira linha** · Mostre uma porta fechada e segure o plano por um instante.
- **Segunda linha** · Corte para a reação de quem ouve a maçaneta girar.

## Produção com Paperclip

No Windows, execute `Iniciar-Paperclip.cmd` e mantenha o terminal aberto. Ele usa o pacote oficial `paperclipai@2026.1202.0`, Node.js 24.11+ e PostgreSQL embutido. Na primeira execução, é preciso estar conectado à internet para baixar o pacote. No Ubuntu, na pasta do projeto, execute `npx --yes paperclipai@2026.1202.0 run --bind loopback --data-dir ./dados/paperclip`. A interface do Paperclip fica em `http://127.0.0.1:3100`. Inicie o Corte com `Iniciar.cmd` ou `python3 server.py --open`.

Em **Vídeo**, use **Conectar Paperclip local** uma vez. O Corte cria uma empresa própria e passa a encaminhar cada novo briefing a uma tarefa do Paperclip. O roteirista executa pelo adaptador de processo do Paperclip e usa o molde ou o modelo local selecionado no briefing. As opções de execução de cada agente continuam em **Equipe**. Mantenha os dois servidores em execução. Use o usuário local confiável do Paperclip ou defina `CORTE_PAPERCLIP_TOKEN` com um token de operador no ambiente do servidor Corte para uma instância local autenticada.

Na produção, **Pedir ajuste** encaminha a orientação ao roteirista. No molde, selecione a cena e informe a nova fala. Com Ollama, descreva a mudança para uma cena ou para o roteiro completo. Compare as versões e use **Aprovar e montar** para enviar a versão escolhida pela revisão (a atual) ao navegador. A entrega do arquivo conclui a tarefa no Paperclip. Para usar uma observação feita na tarefa, clique em **Consultar comentários no Paperclip** e **Usar no pedido de ajuste**.

Se o Paperclip parar, as mensagens ficam no SQLite e o Corte tenta enviá-las novamente. A tela da produção mostra a sincronização pendente. As produções anteriores à conexão continuam acessíveis. Ao copiar o projeto, trate a pasta `dados/paperclip` como privada, pois contém o banco e as chaves da instância. [API de tarefas do Paperclip](https://docs.paperclip.ing/reference/api/issues/)

## Escrever com IA local

O coordenador distribui o briefing por regras e o produtor monta as cenas no navegador. O roteirista tem dois modos: um molde determinístico e um modelo de linguagem via Ollama. Para usar o segundo, instale o [Ollama](https://ollama.com/), inicie o serviço local e instale um modelo de texto compatível com sua máquina (por exemplo, `ollama pull qwen2.5:3b`). Para baixar o modelo, é preciso estar conectado à internet.

Em **Equipe**, abra o roteirista titular, clique em **Editar agente** e autorize a conexão local com Ollama. Em **Novo vídeo**, escolha o modelo instalado. O servidor envia o tema, as notas, o destino e a duração ao endereço fixo `127.0.0.1:11434`. A imagem de fundo é processada no navegador. O modo de IA registra falhas de conexão ou de formato do roteiro e oferece nova tentativa. Documentação das APIs: [modelos instalados](https://docs.ollama.com/api/tags) e [geração](https://docs.ollama.com/api/generate).

## Gerenciamento

Na **Visão geral**, acompanhe tarefas em andamento, roteiros aguardando aprovação e falhas. Use **Novo setor** para cadastrar uma área em preparação. Em **Equipe**, abra um agente para ver sua função, tarefas atuais, última atividade e ferramentas autorizadas.

Use **Cadastrar agente** para criar um Coordenador, Roteirista ou Produtor de vídeo. Marque **Usar em novas produções** para substituir o titular da função. Produções anteriores continuam vinculadas aos agentes originais. As permissões são verificadas pelo servidor. Uma chamada ao modelo que já foi enviada pode terminar. Ao desativar o produtor, o servidor recusa o próximo sinal de atividade ou o salvamento do arquivo.

A pasta **dados** guarda a base SQLite, as fotos e os vídeos. Faça uma cópia dessa pasta com o servidor encerrado para manter uma cópia de segurança. Na primeira abertura da nova versão, o servidor associa as produções antigas e seus eventos ao setor de Vídeo e incorpora as permissões anteriores à equipe inicial. A página **Atividade** mostra os últimos 150 eventos e permite filtrar por setor e agente. O endereço do painel aceita conexões de loopback. Para usar no navegador do seu PC com o servidor no mini PC, faça um túnel SSH: `ssh -L 8765:127.0.0.1:8765 usuario@ip-do-mini-pc`, depois abra o endereço padrão no seu PC. Nesse modo, o navegador do PC monta o vídeo e o mini PC armazena o arquivo.

Execute `python -B -m unittest -v` para verificar a migração, as permissões e o fluxo de vídeo em bases temporárias.


## Aprendiz: padrões de vídeos virais

A pasta `aprendiz/` traz a ferramenta que analisa vídeos em alta do TikTok e gera uma ficha por vídeo (gancho, estrutura, ritmo de cortes, texto na tela). Ela tem instalação própria, descrita em `aprendiz/README.md`. Quando existe `aprendiz/dados/aprendiz.sqlite`, o roteirista recebe junto com os relatórios do Paperclip um resumo dos padrões de estrutura dos vídeos mais vistos e registra a fonte "Padrões de vídeos virais (aprendiz)" na pauta. Para apontar para outro banco, use a variável `CORTE_APRENDIZ_DB`.

## Equipe de crescimento no Paperclip

O arquivo `equipe_paperclip.py` cria no Paperclip, dentro da empresa do Corte, duas equipes que trabalham por tarefas e rotinas:

| Agente | Função | Rotina |
|---|---|---|
| Analista de métricas | Lê o relatório semanal de cada vídeo e recomenda o que mudar nas próximas pautas. | Recebe a tarefa toda segunda-feira. |
| Coletor de métricas | Agente técnico: lê as métricas do banco do Corte e abre a tarefa do analista. | Segunda-feira, 8h (São Paulo). |
| Líder de pesquisa de nichos | Divide a pesquisa entre os três pesquisadores e monta o ranking de nichos. | Quarta-feira, 9h (São Paulo). |
| Pesquisador de demanda | Volume de busca, tendências e sazonalidade. | Recebe subtarefas do líder. |
| Analista de concorrência e RPM | Concorrentes, frequência de publicação, RPM e CPM estimados. | Recebe subtarefas do líder. |
| Analista de políticas e risco | Regras de monetização, conteúdo infantil, direitos autorais e voz sintética. | Recebe subtarefas do líder. |

Com o Paperclip e o Corte abertos e o Paperclip já conectado no painel, execute na pasta do projeto:

```
py -3 equipe_paperclip.py criar
```

O comando pode ser repetido: ele só cria o que falta. Os agentes que pensam (analista, líder e pesquisadores) usam o adaptador `claude_local`. Para usar outro, informe o nome no fim do comando, por exemplo `py -3 equipe_paperclip.py criar codex_local`. Depois, em cada agente no Paperclip, configure a chave do provedor em **Environment variables** (`ANTHROPIC_API_KEY` para `claude_local`). Para conferir os números que o analista vai receber, execute `py -3 equipe_paperclip.py relatorio`.

## Acesso pelo celular com login (Tailscale)

O Paperclip tem login próprio e pode ser acessado pela rede privada do Tailscale, sem abrir portas na internet. O painel do Corte continua restrito a este PC.

1. Instale o [Tailscale](https://tailscale.com/download) no PC e no celular e entre com a mesma conta.
2. Feche o `Iniciar-Paperclip.cmd`. Na pasta do projeto, execute `npx --yes paperclipai@2026.1202.0 configure --section server --data-dir dados\paperclip` e escolha o modo **authenticated** com exposição **private**.
3. Libere o nome do PC na rede Tailscale (aparece no aplicativo do Tailscale): `npx --yes paperclipai@2026.1202.0 allowed-hostname NOME-DO-PC.SUA-REDE.ts.net --data-dir dados\paperclip`.
4. Abra o `Iniciar-Paperclip.cmd`. O terminal mostra um endereço `board-claim`. Abra esse endereço, crie sua conta e clique em **Claim ownership**.
5. Crie uma chave para o Corte: `npx --yes paperclipai@2026.1202.0 auth login --data-dir dados\paperclip` e depois `npx --yes paperclipai@2026.1202.0 token board create --name corte --never-expires --data-dir dados\paperclip`. Copie o token mostrado (ele aparece uma única vez) para o arquivo `dados\paperclip-token.txt`, sozinho na primeira linha. O `Iniciar.cmd` lê esse arquivo.
6. Reinicie o Corte. No celular, abra `http://NOME-DO-PC.SUA-REDE.ts.net:3100`.

Para conferir: `npx --yes paperclipai@2026.1202.0 doctor --data-dir dados\paperclip`. A pasta `dados` não vai para o GitHub, então o token fica só neste PC. [Login de vários usuários](https://docs.paperclip.ing/how-to/enable-multi-user-login/) · [Acesso privado com Tailscale](https://docs.paperclip.ing/reference/deploy/tailscale-private-access/)

## Pacotes semanais: aprovação, edição e Fábrica

A aba **Pacotes semanais** (`/pacotes`) tem um menu lateral:

- **Aprovação**: totais de peças aguardando, aprovadas, agendadas e publicadas, e a fila de episódios com capa, duração, selos de checagem (áudio, duração, Shorts, formato e sincronia) e os Shorts de cada episódio logo abaixo (dois nos canais musical e narrado, um por pergunta no de explicações curtas). **Aprovar** abre a publicação do pacote com as peças marcadas; **Revisar** abre a edição.
- **Agenda**, **Shorts** e **Publicados**: as peças por data, todos os cortes e o que já está no YouTube.

### Postagem manual (YouTube Studio e TikTok Studio)

Enquanto o envio automático pelo YouTube não estiver liberado, aprove as peças para postar à mão. Na **Publicação** do pacote, marque em cada peça onde ela vai (**YouTube**, **TikTok** ou os dois), ajuste título, descrição e horário, marque **Incluir na decisão** e clique em **Aprovar para postagem manual**. Esse botão não precisa de canal conectado e não envia nada: o Corte só registra a aprovação, o horário e as plataformas. Depois de agendar no YouTube Studio e no TikTok Studio, use **Marcar como postado** em cada plataforma. A peça fica como **Postado à mão** quando todas as plataformas estiverem marcadas e aparece em **Publicados**. Uma peça aprovada para postagem manual ainda pode voltar para **Manter em espera** ou seguir para o envio pelo YouTube; depois de marcada como postada em alguma plataforma, ela não é mais refeita nem reaprovada (desmarque primeiro, se foi engano).
- **Fábrica**: a linha de produção do pacote em andamento (Pauta, Roteiro, Narração e trilha, Montagem, Shorts, Capa, Checagem, Aprovação e Agenda), com o agente de cada estação, o estado e o que está fazendo agora, além da equipe do Paperclip. A tela atualiza a cada 5 segundos.

Na edição de um pacote, o player tem abas para o episódio e os Shorts e botões que pulam para cada rodada. Em **Roteiro por rodada**, altere fala, andamento (BPM), pausa e versos do refrão, e comente cada rodada. Em **Pedido de alterações**, escreva o que quer mudar neste vídeo e clique em **Produzir nova versão**: a **IA de edição** aplica o pedido no roteiro do próprio pacote (falas, refrão, andamento, pausa, som de guia, nomes dos gestos, tom e velocidade da voz e um mascote no canto da tela) e a seção **Edições da IA** mostra o que mudou em cada versão e o que ainda não dá para fazer. Repita até ficar bom. Sem pedido e sem rodada editada, o botão vira **Refazer o pacote** (mesmo roteiro). **Só salvar o comentário** registra o pedido sem refazer o vídeo. Os comentários seguem para a equipe no Paperclip e os gerais entram na próxima pauta.

A IA de edição usa o Claude Code já conectado na sua assinatura (`claude -p`, modelo `opus`, sem ferramentas), então não precisa de chave da API. Troque o modelo com `CORTE_EDITOR_MODELO` e o executável com `CORTE_CLAUDE`. A voz continua sendo a do Cadu: o tom mais agudo deixa um jeito de desenho animado, mas não é voz de criança.

A produção também entrega:

- **Três capas** (`capa-1.jpg` a `capa-3.jpg`) com o título do episódio. Escolha uma em **Capa do episódio**; a escolhida vira `capa.jpg` e vai para o YouTube. Depois que o episódio é aprovado para envio, mantenha-o em espera para trocar a capa.
- **Legendas** (`episodio.srt`, `corte1.srt`, `corte2.srt`) com o tempo de cada fala e verso. O envio ao YouTube anexa a legenda em português; o link **Baixar legenda** fica em cada peça.
- **Conferência de pronúncia**: cada fala sintetizada é transcrita sem a música e comparada com o roteiro. As que o reconhecimento entendeu diferente aparecem em **Pronúncia**, com atalho para a rodada. Usa o [faster-whisper](https://github.com/SYSTRAN/faster-whisper) no ambiente de mídia (`dados\runtime\Scripts\python.exe -m pip install faster-whisper`); o modelo `base` (cerca de 150 MB) é baixado na primeira vez para `dados\runtime\whisper`. Troque o modelo com `CORTE_WHISPER` (por exemplo `small`). Sem o pacote, a conferência é pulada.
- **Agente de agenda**: com pelo menos 3 peças publicadas e medidas em 7 dias, escolhe o dia e a hora com a melhor média de visualizações. Antes disso, usa o padrão (sábado 10h para o episódio, terça e quinta 10h para os Shorts) e explica o motivo na **Agenda**.

O canal musical usa o formato `musical`: trilha original contínua (bateria, baixo, acordes e melodia), falas curtas por cima da música, três chamadas e respostas por rodada e um refrão no fim de cada jogo.

## Roteirista com Claude e contexto da empresa

A cada pauta semanal, o roteirista usa o Claude Opus 5.5 (`claude-opus-5-5`) para propor o tema, os jogos ou os blocos narrados, a abertura e o encerramento. Ele recebe como contexto o relatório mais recente do Analista de métricas e o ranking mais recente da pesquisa de nichos, e registra quais recomendações aplicou. No painel de pacotes, abra **Contexto usado pelo roteirista** para ver as fontes e as recomendações usadas. O mesmo resumo segue para o produtor na tarefa do Paperclip. Os roteiros curtos feitos com Ollama também recebem um resumo desse contexto.

O Corte copia do Paperclip, a cada 10 minutos, as tarefas concluídas "Relatório semanal de métricas" e "Pesquisa semanal de nichos rentáveis". O conteúdo fica no banco e em `dados\contexto\contexto.md`.

Para ativar:

1. Instale o pacote da Anthropic no Python do Corte: `py -3 -m pip install anthropic`.
2. Entre com `ant auth login` ou crie o arquivo `dados\anthropic-key.txt` com a chave da API na primeira linha. A pasta `dados` não vai para o GitHub.
3. Reinicie o Corte e o Paperclip.

Sem pacote ou sem chave, a pauta sai do molde local e o painel mostra o aviso. Para trocar o modelo, defina a variável `CORTE_ROTEIRISTA_MODELO` (por exemplo `claude-sonnet-5-5`). Custo estimado com o Opus 5.5: cerca de US$ 0,30 por pauta semanal.

## Canal de explicações curtas (ciência, tecnologia e IA, notícias)

Em **Pacotes semanais > Configurações**, escolha o formato **Explicações curtas** num perfil novo ou no atual. O pacote da semana tem 6 perguntas, cada uma um Short de 30 a 40 segundos, e um episódio que junta todas. Os temas giram por pilar: 3 perguntas de ciência e 3 de tecnologia e IA. Cada pergunta entra numa série fixa: em ciência, "E se…", "Por que o corpo…", "Escala" e "Mito ou verdade"; em tecnologia, "Recurso escondido", "Como funciona" e "Verdade ou golpe".

O pilar de notícias globais já está pronto, mas começa desligado. Para ligar, defina `CORTE_NOTICIAS=1`: o pacote passa a ter 2 perguntas de notícias da semana.

Como os agentes trabalham nesse formato:

1. **Pesquisa de notícias** (só com `CORTE_NOTICIAS=1`): o roteirista busca na web as notícias dos últimos 7 dias antes de escrever. As perguntas de notícia só usam o que essa pesquisa trouxe.
2. **Roteiro**: o Claude escreve pergunta, série, gancho de até 12 palavras (de preferência com o número ou a consequência primeiro), fala de 380 a 500 caracteres, título do Short, a cena que aparece na tela e a fonte de cada fato. Ele recebe as perguntas das semanas anteriores para não repetir.
3. **Revisão de qualidade**: o estúdio confere gancho, tamanho da fala, aberturas proibidas ("Você sabia", "Neste vídeo"), siglas que a voz lê mal, fontes e perguntas repetidas. O que falhar volta uma vez para o roteirista.
4. **Checagem de fatos**: uma segunda chamada ao Claude, com busca na web, marca cada pergunta como confirmada, duvidosa ou errada. O que vier errado é reescrito uma vez e checado de novo. Veja o resultado em **Checagem de fatos** no pacote e, por pergunta, em **Roteiro por rodada**.
5. **Título e descrição**: cada Short sai com o próprio título e as fontes na descrição.
6. **Shorts**: toda pergunta vira um Short, publicado um por dia de domingo a sexta às 10h (com notícias ligadas, os que passarem de seis vão às 18h). A revisão de qualidade aceita falas de 340 a 520 caracteres, o mesmo limite da montagem.

Esse formato não tem molde local: sem a chave da Anthropic, o pacote fica em erro com nova tentativa em vez de publicar um roteiro sem fato checado. Custo estimado com o Opus 5.5: de US$ 0,60 a US$ 1,50 por pacote, conforme quantas buscas e correções forem necessárias. `CORTE_CHECAGEM=0` desliga a checagem de fatos.

Para produzir uma pauta escrita fora dos agentes (por exemplo, quando a chave da Anthropic não está disponível), salve-a no formato do roteirista, como em `pautas/pauta-2026-12-19.json`, e execute `py -3 importar_pauta.py pautas/pauta-2026-12-19.json 2026-12-19` com o Corte aberto. A pauta passa pela mesma revisão de qualidade e entra direto na fila do produtor. O campo opcional `checagem` traz a checagem de fatos feita à mão e aparece em **Checagem de fatos**. Se ainda não houver um canal de explicações curtas, o importador cria um desligado da pauta automática; ligue-o em **Configurações** quando a chave estiver configurada.

**Cenas animadas.** Cada pergunta é contada como uma história em 4 a 7 cenas. Em cada cena, o roteirista escolhe o trecho da fala, um texto de destaque (o número ou a palavra-chave) e uma animação do catálogo de `cenas.py`: a Terra girando ou parando, um contador, uma viagem entre astros, barras de comparação, dia e noite, o corpo e a coluna, uma mola, um celular com conversa, alerta ou busca circulando, uma prova de múltipla escolha, ondas de áudio, um calendário e o balão de comentário do fim. Tudo é desenhado no PC, sem imagens de terceiros, a 24 quadros por segundo, com a legenda da fala na tela e uma barra de progresso. O ritmo segue o guia de referência de animação: a legenda aparece no alto, palavra por palavra, cada uma em fade; a palavra-gatilho da cena (campo "gatilho" do roteiro; sem ele, a palavra mais longa do destaque que aparece na fala) entra em negrito com uma caixa de destaque, e é nela que a animação começa a se mexer e o rótulo aparece. Depois a animação fica parada até o fim da cena. Nada entra com salto ou mudança de tamanho, as cenas trocam com um mergulho rápido no preto (cerca de 0,45 s) e a câmera avança devagar durante cada cena. Os tempos ficam no topo da seção "ritmo das cenas" de `cenas.py`. A narração é gravada cena a cena, então a animação acompanha a voz. Se a fala for editada depois sem refazer as cenas, a pergunta volta para a tela simples. Para trocar o roteiro de um pacote que ainda não foi publicado, use `py -3 importar_pauta.py ARQUIVO.json AAAA-MM-DD --substituir`.

Os agentes do Paperclip criados antes desta versão continuam com as instruções antigas. Para usar as novas (analista comparando ganchos e pilares, pesquisa com ranking por pilar), apague a equipe no Paperclip e rode `py -3 equipe_paperclip.py criar` de novo, ou copie o texto novo de `equipe_paperclip.py` para o AGENTS.md de cada agente.

## Skills dos agentes

A pasta `skills` guarda as instruções que os agentes leem em cada tarefa. O roteirista recebe `planejar-episodio`, `conformidade-infantil` e `youtube` no canal infantil, e `roteiro-curiosidades` e `youtube` no canal de explicações. O produtor recebe `produzir-audio-cenas`, `extrair-cortes`, `ffmpeg` e `whisper`. A equipe de métricas e de nichos consulta `youtube` e `conformidade-infantil`. Para criar ou ajustar uma skill, use `skills/skill-creator`.

As skills `ffmpeg`, `whisper`, `youtube` e `skill-creator` vêm de outros autores. Elas foram revisadas e fixadas por commit, e a origem, a licença e as alterações estão em `skills/TERCEIROS.md`. Antes de atualizar uma delas, baixe o commit novo, revise o código de novo e registre a revisão nesse arquivo.
