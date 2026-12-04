# Gerador de podcast a partir de PDF

Aplicativo desktop em Python. Ele extrai texto de um PDF, recebe um diálogo da API NVIDIA em streaming, envia as falas concluídas ao motor de voz conforme são produzidas e reproduz o áudio decodificado à medida que chega. O fluxo também grava o MP3 final para ouvir novamente.

## Requisitos

- Python 3.10 ou mais recente
- Tesseract OCR e dados de idioma para PDFs escaneados
- FFmpeg, usado para decodificar e gravar o áudio em streaming
- Acesso à internet para a API NVIDIA (e para o Edge TTS, se escolher esse motor de voz)
- Chave da API NVIDIA para gerar o roteiro
- Saída de áudio disponível no sistema para reprodução automática

No Ubuntu/Debian, instale os componentes do sistema com `sudo apt install tesseract-ocr tesseract-ocr-por tesseract-ocr-eng ffmpeg libportaudio2`.

## Instalação

1. Crie um ambiente virtual. Em máquinas sem GPU NVIDIA, instale primeiro o PyTorch só-CPU, que é bem menor que a versão com CUDA: `pip install torch --index-url https://download.pytorch.org/whl/cpu`. Depois instale as dependências listadas em `requirements.txt`.
2. Copie `.env.example` para `.env`.
3. Inicie o aplicativo, abra **Configurações → API e preferências…** e informe a chave NVIDIA. Use **Testar conexão** para validar a chave; depois clique em **Salvar**. O motor de voz padrão é o Kokoro, com as vozes `pf_dora` e `pm_alex`.
4. Execute `python main.py`.

As chaves são guardadas no cofre de credenciais do sistema operacional (no Linux, Secret Service/GNOME Keyring). As preferências ficam em SQLite no diretório de configuração do usuário. O banco SQLite não armazena a chave da API. Em uma instalação antiga, a chave existente em `.env` é migrada para o cofre ao iniciar o aplicativo; depois de confirmar a migração, remova `NVIDIA_API_KEY` do `.env`.

## Uso

1. Selecione um PDF.
2. Clique em **Gerar podcast**.
3. Acompanhe o status. A NVIDIA transmite o roteiro; falas completas seguem imediatamente para o motor de voz. O áudio é decodificado, reproduzidos após atingir `AUTOPLAY_BUFFER_SECONDS` e gravados em um arquivo temporário enquanto o fluxo continua.
4. Os MP3, roteiros e metadados são salvos em `podcasts/` por padrão. Selecione um item do histórico e use **▶ Play selecionado** para ouvir novamente.
5. Acompanhe as etapas na área **Logs do processo** ou abra `podcasts/podcast-generator.log`. O arquivo inclui data/hora, componente, lotes e erros técnicos; ele é rotacionado automaticamente para limitar o espaço usado.

A chamada à NVIDIA usa streaming de ponta a ponta; o áudio pode começar antes de o roteiro terminar de ser gerado. O tempo máximo sem receber dados da NVIDIA é de 600 segundos por padrão; ajuste `NVIDIA_READ_TIMEOUT` no `.env` se necessário (o valor aceito pelo aplicativo fica entre 120 e 1800 segundos).

O roteiro pede cerca de 8 a 10 minutos de conversa. Se a NVIDIA devolver uma resposta curta ou interrompida, o aplicativo solicita até três continuações; se ainda terminar no meio da frase, o processo acusa erro e não sintetiza/salva um MP3 incompleto. O limite de cada resposta é `NVIDIA_MAX_TOKENS` (padrão 5500, configurável entre 1500 e 8000).

No Linux, o chaveiro do sistema precisa estar instalado e desbloqueado para salvar ou ler a chave. Se a janela não conseguir acessar o cofre, desbloqueie o GNOME Keyring/Secret Service e reabra o aplicativo.

## Motor de voz

- **Kokoro** (padrão, `TTS_ENGINE=kokoro`): modelo Kokoro-82M rodando localmente na CPU, sem internet e sem chave. O primeiro uso baixa o modelo do Hugging Face (~330 MB). Vozes pt-BR: `pf_dora` (feminina), `pm_alex` e `pm_santa` (masculinas). `KOKORO_SPEED` ajusta a velocidade da fala (0.5 a 2.0). Numa CPU de 6 núcleos/12 threads, ele gera o áudio cerca de 2 vezes mais rápido que o tempo real.
- **Edge TTS** (`TTS_ENGINE=edge`): vozes neurais da Microsoft, sintetizadas online sem chave de API. Vozes pt-BR: `pt-BR-FranciscaNeural`, `pt-BR-ThalitaMultilingualNeural` e `pt-BR-AntonioNeural`.

O motor e as vozes também podem ser trocados em **Configurações → API e preferências…**.

Com o Edge TTS, a síntese depende da conexão e do serviço da Microsoft. Se os lotes demorarem mais que a reprodução, poderão ocorrer pausas; aumente `AUTOPLAY_BUFFER_SECONDS` para acumular mais áudio antes do início automático. O botão **▶ Play selecionado** abre o MP3 salvo no reprodutor padrão do sistema.

## Testes

Execute `python -m unittest discover -s tests`.
