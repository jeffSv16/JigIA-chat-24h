# JigIA

Chat com IA que conversa, lembra do que foi dito ao longo do dia e esquece sozinho depois de 24 horas. Projeto de portfólio para aprender uma stack nova: Python, FastAPI, SvelteKit e Redis. Sem login e sem objetivo comercial.

A IA responde de verdade e só lembra do que foi dito neste dia. Passou de 24 horas, a conversa some.

## Por que 24 horas

A conversa mora numa chave só do Redis, `conversa:{id}`.

- Cada mensagem guarda a hora em que nasceu. Na leitura, o que passou de 24 horas sai da lista.
- A chave nasce com TTL de 24 horas. Esse prazo só é renovado quando chega mensagem nova. Se ninguém falar, o Redis apaga a conversa sozinho — sem job de limpeza.
- **Apagar agora** remove a chave na hora.

O id da conversa fica no navegador (`localStorage`). Não tem conta nem login.

## Como uma mensagem anda

1. A pessoa escreve na tela (SvelteKit).
2. A tela chama `POST /api/chat`.
3. A API lê o histórico ainda válido e acrescenta a mensagem.
4. Esse histórico vai para o Groq, que responde com o que já foi dito no dia.
5. A API grava de novo, com TTL de 24 horas, e devolve a conversa.
6. A tela mostra o dia inteiro.

```
navegador (SvelteKit, porta 5173)
        |  /api/chat
        v
FastAPI (porta 8000)
        |  chave conversa:{id}
        v
Redis (TTL 24h)
```

O SvelteKit encaminha `/api` para o FastAPI, então o navegador fala com uma origem só.

## Stack

| Parte    | Tecnologia              |
| -------- | ----------------------- |
| Front    | SvelteKit + TypeScript  |
| Backend  | Python + FastAPI        |
| Memória  | Redis com TTL de 24h    |
| IA       | Groq, modelo `openai/gpt-oss-120b`, trocável por `AI_PROVIDER` |
| Subir    | Docker Compose          |

A chave fica só em variável de ambiente. O repositório leva o `.env.example`, sem chave. A chave gratuita sai de [console.groq.com/keys](https://console.groq.com/keys) e entra em `GROQ_API_KEY` no `.env`.

Nota sobre o modelo: o Llama 3.3 70B foi removido do plano gratuito da Groq em agosto de 2026, por isso o padrão atual é `openai/gpt-oss-120b`. Para usar outro modelo, defina `GROQ_MODEL`.

## Como rodar

Com Docker instalado, na pasta do projeto:

```bash
docker compose up --build
```

Abra [http://localhost:5173](http://localhost:5173). A documentação da API fica em [http://localhost:8000/docs](http://localhost:8000/docs).

Para testar o fluxo: envie uma mensagem, envie outra e veja a segunda citar a primeira. **Apagar agora** limpa a conversa. Se a conversa ficar quieta por 24 horas, o Redis apaga sozinho.

### Testes, sem Redis

Na pasta `backend`, com Python 3.12:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

Os testes usam uma memória em dicionário com a mesma regra das 24 horas. O Redis de verdade entra quando o Compose sobe.

### Sem Docker

Suba um Redis em `localhost:6379`, copie `.env.example` para `.env` e ajuste se precisar. Sem Redis, dá para ver a tela com `MEMORY_BACKEND=memory` — essa memória morre quando a API fecha e não substitui o TTL do Redis.

```bash
# terminal 1
cd backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000

# terminal 2
cd frontend
npm install
npm run dev
```

## Próximos passos

- Suporte a imagem, documento e áudio, convertidos em texto e incorporados à mesma memória de 24 horas.
- Demonstração visual (GIF) do funcionamento do chat neste README.
