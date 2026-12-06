# Estúdio Corte — contexto para continuar no Codex

**Situação em 25 de novembro de 2026.** Gabriel já recebeu a primeira versão e abriu o painel no Windows. O objetivo imediato é dar à equipe de produção uma referência editorial reutilizável para vídeos verticais. Este documento reúne o contexto necessário para retomar o trabalho em outra sessão. O código está no ZIP indicado ao final.

## O que Gabriel quer construir

Um sistema na própria máquina, organizado como uma empresa de agentes. Gabriel quer criar agentes por função e ver, pelo navegador, quem está trabalhando, em qual tarefa, quais ferramentas cada agente pode usar e quais conexões estão autorizadas. A visão mais ampla inclui tarefas pessoais. A primeira equipe escolhida atende à produção de roteiros e vídeos para Reels e TikTok. A oficina de scooters é um tema real para experimentar o formato. Outros temas também cabem no estúdio.

Gabriel usa Windows e tem um mini PC com Ubuntu e 8 GB de RAM. Já trabalha com n8n, Botpress e Google Calendar. Esses serviços, além de FastAPI, PostgreSQL e FFmpeg, entraram na conversa como possibilidades de arquitetura. O protótipo entregue usa Python, SQLite e renderização no navegador. A central de gerenciamento local é uma decisão do usuário.

## O que já funciona

| Função | Comportamento implementado |
|---|---|
| Coordenador | Recebe tema, notas, plataforma, duração e foto opcional. Cria a produção, registra o evento e encaminha os dados ao roteirista por regras. |
| Roteirista | Gera quatro cenas por molde local ou por um modelo de texto no Ollama. Entrega gancho, contexto, revelação e chamada final. Gabriel pode editar as quatro falas antes de aprovar. |
| Produtor de vídeo | Após a aprovação, monta no navegador um vídeo silencioso em 720 × 1280, com cartelas animadas e uma foto opcional de fundo. Prefere MP4 e aceita WebM conforme o codificador disponível. |

O painel tem as áreas **Painel**, **Equipe e acessos** e **Atividade**. As permissões passam pelo servidor. A conexão do roteirista com o Ollama começa desligada e tem autorização própria. Cada projeto guarda roteiro, estado, arquivo gerado e eventos. A produção pode durar 12, 20 ou 30 segundos. A aba deve permanecer visível durante a montagem.

O cadastro de novos tipos de agente faz parte da visão futura. Também estão em aberto narração, mídia independente por cena, animação 3D, publicação em redes e acompanhamento de métricas. O editor atual trabalha com três funções fixas.

## Como retomar o código

Extraia `Estudio-Corte.zip` e abra no Codex a pasta que contém `server.py`. Coloque este Markdown na mesma pasta para que a nova sessão possa consultá-lo.

| Arquivo ou diretório | Conteúdo |
|---|---|
| `server.py` | Servidor HTTP local, SQLite, ciclo das tarefas, registro de eventos, verificações de permissão e integração Ollama. |
| `index.html`, `app.js`, `style.css` | Interface, formulário de produção, revisão, aprovações e gerenciamento de acessos. |
| `video.js` | Desenho das cartelas em Canvas e codificação do vídeo com MediaRecorder. |
| `Iniciar.cmd`, `LEIA-ME.md` | Inicialização no Windows e instruções para executar a versão entregue. |
| `dados/` | Criada em execução. Contém a base SQLite, fotos e vídeos do usuário. |

Com Python 3.9+ e Chrome ou Edge, abra `Iniciar.cmd` no Windows ou execute `python3 server.py --open` no Ubuntu. O painel usa `http://127.0.0.1:8765`. O roteirista consulta o serviço opcional Ollama em `http://127.0.0.1:11434`.

**Verificação registrada na entrega.** Foram testados permissões, edição, aprovação, recuperação de uma montagem interrompida, persistência e download. O Chrome gerou e reproduziu um MP4 de 12 segundos em 720 × 1280. O ambiente daquela sessão bloqueou a conexão local entre navegador e servidor, então as duas partes foram verificadas separadamente. A geração com um modelo Ollama real ainda precisa de validação. Depois, Gabriel mostrou uma captura do formulário aberto em sua máquina.

## Como interpretar “Notas de conteúdo”

Gabriel começou com o tema “como cuidar da sua bateria”, selecionou Reels + TikTok, 20 segundos e **Molde local editável**. Ao escrever uma orientação genérica em um parágrafo, apareceu o aviso pedindo contexto e revelação em linhas separadas.

- **Molde local editável:** o tema vira o gancho. A primeira linha não vazia das notas vira o contexto. As demais linhas são reunidas na revelação. A quarta cena recebe uma chamada padrão editável. Cada cena comporta até 135 caracteres. Nesse modo, um link ou uma instrução de direção pode acabar visível no vídeo.
- **Ollama:** as notas são um briefing para o modelo. O servidor envia tema, notas, plataforma e duração e pede quatro falas. Para usar a referência visual, forneça uma descrição do que acontece nas cenas. Colar apenas a URL não dá ao modelo acesso ao Reel.

## Referência editorial entregue por Gabriel

Gabriel indicou um Reel por considerar suas métricas boas e enviou uma gravação de tela de aproximadamente 71 segundos. A conversa não trouxe dados de retenção nem comparação entre publicações que permitam atribuir o desempenho a uma técnica. O que se pôde observar foi a construção visual da explicação.

| Momento aproximado | O que a gravação mostra | Aplicação em um vídeo original |
|---|---|---|
| 0–5 s | Uma pessoa encontra uma barata no banheiro. A câmera revela outras sob o piso. | Começar com uma situação reconhecível e levantar uma pergunta visual. |
| 5–21 s | A câmera segue o encanamento e aproxima um detalhe marcado com seta e rótulo. | Guiar o olhar até o detalhe que explica o fenômeno. |
| 21–39 s | A montagem alterna o que a pessoa faz no banheiro com o que ocorre sob o ralo. | Associar uma ação externa à sua consequência. |
| 39–59 s | Um corte lateral mostra a água, seu nível e uma indicação de 5 cm. | Tornar a mudança visível mantendo o enquadramento. Usar medidas verificadas quando forem relevantes. |
| 59–70 s | A cena retorna ao ralo, mostra outra ação e revela o resultado por dentro. | Resolver a pergunta inicial mostrando o efeito. |

As legendas são curtas, brancas e com contorno escuro. Setas e medidas ficam junto do detalhe. A interface do Instagram pertence à gravação de tela. O princípio a adaptar é **mostrar a situação, revelar o mecanismo e voltar ao resultado**. Em um vídeo de oficina, o close do painel ou do multímetro pode cumprir o papel da vista em corte.

### Contexto para cada agente

- **Coordenador:** escolha uma dúvida demonstrável. Descreva a ação inicial, o detalhe escondido e a observação que permite responder. Identifique dados realmente medidos.
- **Roteirista:** comece no instante em que a pessoa percebe algo estranho. Escreva uma frase curta por mudança visível. Termine respondendo à pergunta de abertura.
- **Produtor:** planeje situação externa, detalhe, comparação e retorno. Mantenha o objeto reconhecível entre os planos. Na versão atual, converta essa intenção em texto e foto. Para reproduzir a alternância de planos, será preciso acrescentar suporte a mídia por cena.

### Caso de teste para retomar a produção

**Tema:** Por que a barra da bateria cai quando eu acelero e volta quando eu paro?

**Notas para o molde local** — colar as duas linhas com uma quebra real entre elas.

```text
Quando você acelera, o motor exige mais corrente e a tensão da bateria pode cair.
Ao aliviar o acelerador, a tensão pode subir de novo. A barra volta sem a bateria ter recarregado.
```

**Chamada final editada:** Quer comparar a indicação do painel? Confira com a scooter parada, em condições parecidas.

**Briefing alternativo para Ollama:** “Crie quatro falas curtas em português brasileiro para um vídeo de 20 segundos dirigido a quem comprou a primeira scooter elétrica. Abra com a barra da bateria caindo na aceleração. Aproxime o painel, explique que a tensão pode cair sob carga e mostre o que muda ao aliviar o acelerador. Encerre com uma dica de comparação em condições semelhantes. Use apenas os fatos fornecidos e entregue as falas na ordem das imagens.”

Em outro teste real mencionado por Gabriel, a medição passou de 59,8 V antes da volta para 59,3 V depois, enquanto todas as barras continuaram acesas. Esses números são observações antes e depois do percurso. A tensão mínima durante a aceleração e a causa da indicação de barras cheias ficaram em aberto.

## Ponto de retomada sugerido

A referência hoje está documentada em Markdown. Para aplicá-la a uma produção, Gabriel cola o briefing manualmente. Uma evolução próxima é permitir que ele selecione **“Explicação visual em corte”** no formulário, veja quais orientações cada agente recebeu e conserve essa escolha no histórico do projeto. Essa é uma proposta para a próxima iteração. O usuário ainda pode escolher priorizar o cadastro de agentes ou a montagem com vários clipes.

Mensagem que Gabriel pode usar para abrir a próxima sessão do Codex:

> Leia este documento e o LEIA-ME do Estúdio Corte. Confira no código como o briefing passa do coordenador para o roteirista e chega à aprovação do produtor. Quero continuar a partir da versão entregue. Minha prioridade é reutilizar a referência do Reel nas produções e enxergar no painel o contexto recebido por cada agente. Apresente a menor alteração que realiza isso e como posso testá-la com o exemplo da scooter.

## Materiais de origem

- [Código da primeira versão — Estudio-Corte.zip](https://chatgpt.com/library?file_id=libfile_a6374b59de388191808dfa8baaa57a92&account_id=personal)
- [Referência editorial completa — Referencia-Reels-Corte-3D.md](https://chatgpt.com/library?file_id=libfile_08171be05a048191a8d790633d954977&account_id=personal)
- [Gravação de tela enviada por Gabriel](https://chatgpt.com/library?file_id=libfile_d54b9f46310081918bdbfd6a2c33e9a0&account_id=personal)
- [Reel original](https://www.instagram.com/reel/DgITyCYuh_J/)
