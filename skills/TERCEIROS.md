# Skills de terceiros

Cópias revisadas e fixadas por commit. Não atualize com `npx skills add` nem pelo nome: baixe o commit novo, revise de novo e registre aqui.

Revisão de 07/12/2026: leitura de todos os SKILL.md e arquivos de referência, busca por downloads, comandos ocultos, base64, chamadas de rede, pedidos de credenciais e caracteres Unicode invisíveis. Nada malicioso encontrado.

| Skill | Origem e commit | Licença | Alterações nesta cópia | Quem usa |
| --- | --- | --- | --- | --- |
| `skill-creator` | [anthropics/skills](https://github.com/anthropics/skills/tree/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/skill-creator) `c82f95b` | Apache-2.0 (`LICENSE.txt`) | Nenhuma | Quem cria ou ajusta skills do Corte. Os scripts de avaliação chamam `claude -p` e gastam uso do Claude |
| `ffmpeg` | [digitalsamba/claude-code-video-toolkit](https://github.com/digitalsamba/claude-code-video-toolkit/tree/8938de198bd1c733e7db840b473dbf1078ff33c2/.claude/skills/ffmpeg) `8938de1` | MIT (`LICENSE`) | Removida a seção final que oferecia abrir PR no repositório de origem | Produtor de vídeo |
| `whisper` | [terminalskills/skills](https://github.com/terminalskills/skills/tree/42289059901710441bfa8081c08c3a9f36b93f9c/skills/whisper) `4228905` | Apache-2.0 (`LICENSE`) | Removido `_scores.json` (metadados do catálogo) | Produtor de vídeo. Use faster-whisper local: a opção da API da OpenAI tem custo |
| `youtube` | [AgriciDaniel/claude-youtube](https://github.com/AgriciDaniel/claude-youtube/tree/84c3fa6805200632fadb4fe2795ef265511271c7/skills/claude-youtube) `84c3fa6` | MIT (`LICENSE`) | Removida a pasta `execution/` (scripts com chave da API e OAuth). Nova descrição, mais restrita, e bloco "Regras do Corte" no topo | Roteirista, equipe de nichos, Analista de métricas |

## Avaliadas e não incluídas

- `piper-tts-training` (sammcj/agentic-coding): o autor moveu a skill para `Skills_disabled`. Sem manutenção.
- vidIQ: plugin ligado a conta e créditos pagos. Instalar só se o dono assinar a vidIQ.
- Remotion: muda a pilha de montagem para Node e exige licença paga acima de 3 pessoas. Aguarda decisão do dono.
- ElevenLabs: API paga e termos de uso comercial da música a conferir.
