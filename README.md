# Calleb

Agente para navegar menus de call center e assumir a conversa quando chegar a um atendente. Código em Python/FastAPI, organizado em `src/api`, `src/agents`, `src/core` e `src/services` como no [nino-backend](https://github.com/joaomadruga/nino-backend).

## Fluxo

1. `POST /calls` cria uma chamada de saída pela Twilio.
2. Um Media Stream unidirecional entrega o áudio do atendimento ao servidor. O áudio é dividido em trechos por detecção simples de voz e transcrito por `whisper-1`.
3. `gpt-6-luna` recebe o objetivo, o histórico e a transcrição. A saída segue JSON Schema estrito e é validada por Pydantic: `digits`, `voice`, `hangup` ou `wait`.
4. `digits` troca temporariamente o TwiML para `<Play digits>` e reinicia o stream de escuta. `hangup` encerra a chamada. `wait` mantém a escuta.
5. `voice` abre automaticamente `gpt-live-1.1` com o objetivo e o histórico do menu e redireciona **a mesma chamada** para um Media Stream bidirecional. O servidor converte áudio μ-law 8 kHz da Twilio para PCM 24 kHz do Live e vice-versa.

O Live só inicia na etapa de voz. A Twilio cobra a chamada e possivelmente recursos de Media Streams separadamente; confira os preços da sua conta. O stream é interrompido brevemente a cada envio de DTMF, pois a Twilio não aceita injeção de DTMF de saída no Media Stream bruto.

## Configuração

```bash
cp .env.example .env
uv sync
uv run uvicorn src.api.main:app --host 0.0.0.0 --port 8000
```

Preencha `.env` com a chave OpenAI, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, um número Twilio habilitado para voz em `TWILIO_FROM_NUMBER`, um token próprio em `CALL_CONTROL_TOKEN` e `PUBLIC_BASE_URL` com a URL HTTPS pública da API. O host precisa aceitar WebSockets `wss://` no mesmo domínio. Configure o proxy para preservar o upgrade WebSocket e o cabeçalho `X-Twilio-Signature`.

`POST /calls` recebe `{"destination":"+5511999999999","goal":"Chegar ao atendente para resolver minha solicitação"}` e devolve `call_id` e `twilio_sid`. `GET /calls/{call_id}` informa o modo e as decisões. `POST /calls/{call_id}/digits` aceita `{"digits":"1"}` para intervenção manual; `POST /calls/{call_id}/hangup` encerra a chamada. Esses endpoints exigem o token de controle no cabeçalho `Authorization: Bearer`. Os WebSockets e o callback de status verificam a assinatura Twilio.

## Limites atuais

O estado fica em memória; rode uma única instância até adicionar armazenamento compartilhado e roteamento consistente de WebSocket. O detector de voz usa limiar fixo e pode confundir música ou ruído com fala. A pausa máxima configurada para o menu é de duas horas. Não houve teste de ponta a ponta com uma conta Twilio real; faça esse teste antes de uso com clientes.

`whisper-1` foi mantido conforme especificado, mas está depreciado e tem desligamento anunciado para 26 de fevereiro de 2027.
