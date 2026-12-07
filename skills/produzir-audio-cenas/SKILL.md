---
name: produzir-audio-cenas
description: Montar no Corte um episódio narrado ou musical a partir de roteiro por blocos, com voz local e arte original.
---

# produzir audio cenas

Execute o estágio de produção por meio de `weekly.work`. O processo de mídia recebe `roteiro.json` e o diretório da revisão. Use `episode_media.score` para combinar as falas em português, os gestos e as pausas. Nos blocos musicais, `score_musical` gera a trilha original (bateria, baixo, acordes e melodia), abaixa a música enquanto a voz fala e marca cada tempo na imagem. Componha a imagem no formato de cada peça. Preserve os blocos íntegros para reutilização após interrupção. Valide vídeo, áudio, amplitude e sincronismo com `episode_media.validate`. Entregue a capa, os MP4 e o manifesto com hashes para a conferência do coordenador.

