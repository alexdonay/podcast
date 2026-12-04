# Gerador de podcast a partir de PDF

Aplicativo desktop em Python. Ele extrai texto de um PDF, usa a API NVIDIA para criar um diálogo em português entre uma mulher e um homem e sintetiza as falas em lotes com duas vozes Edge TTS. O áudio começa a tocar automaticamente quando o pré-buffer alcança o tempo configurado; para roteiros curtos, começa assim que o último lote fica pronto. O arquivo completo também é salvo para reprodução posterior.

## Requisitos

- Python 3.10 ou mais recente
- Tesseract OCR e dados de idioma para PDFs escaneados
- FFmpeg, usado para decodificar e juntar os áudios MP3
- Acesso à internet para o Edge TTS
- Chave da API NVIDIA para gerar o roteiro
- Saída de áudio disponível no sistema para reprodução automática

No Ubuntu/Debian, instale os componentes do sistema com `sudo apt install tesseract-ocr tesseract-ocr-por tesseract-ocr-eng ffmpeg libportaudio2`.

## Instalação

1. Crie um ambiente virtual e instale as dependências listadas em `requirements.txt`.
2. Copie `.env.example` para `.env`.
3. Informe `NVIDIA_API_KEY`. As vozes padrão são `pt-BR-FranciscaNeural` e `pt-BR-AntonioNeural`; personalize-as com `TTS_FEMALE_VOICE` e `TTS_MALE_VOICE`.
4. Execute `python main.py`.

As credenciais ficam em `.env`, que está ignorado pelo Git. Não compartilhe esse arquivo.

## Uso

1. Selecione um PDF.
2. Clique em **Gerar podcast**.
3. Acompanhe o status. Depois que houver `AUTOPLAY_BUFFER_SECONDS` segundos de áudio prontos, a reprodução começa enquanto os demais lotes continuam sendo gerados.
4. Os MP3, roteiros e metadados são salvos em `podcasts/` por padrão. Selecione um item do histórico e use **▶ Play selecionado** para ouvir novamente.
5. Acompanhe as etapas na área **Logs do processo** ou abra `podcasts/podcast-generator.log`. O arquivo inclui data/hora, componente, lotes e erros técnicos; ele é rotacionado automaticamente para limitar o espaço usado.

A chamada à NVIDIA usa streaming para exibir o progresso enquanto o roteiro é gerado. O tempo máximo sem receber dados é de 600 segundos por padrão; ajuste `NVIDIA_READ_TIMEOUT` no `.env` se necessário (o valor aceito pelo aplicativo fica entre 120 e 1800 segundos).

A síntese de voz depende da conexão e do serviço Edge TTS. Se os lotes demorarem mais que a reprodução, poderão ocorrer pausas; aumente `AUTOPLAY_BUFFER_SECONDS` para acumular mais áudio antes do início automático. O botão **▶ Play selecionado** abre o MP3 salvo no reprodutor padrão do sistema.

## Testes

Execute `python -m unittest discover -s tests`.
