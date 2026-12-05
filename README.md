# Regra é regra: o assistente virtual do Residencial Aurora

Assistente do Residencial Aurora construído com Google ADK, exposto por uma API própria em FastAPI. Modera reservas de áreas comuns, autorizações de visitante e dúvidas sobre o regulamento interno, com cinco garantias de negócio impostas em código — não em prompt.

## Arquitetura

Um agente principal distribui cada mensagem para um dos três especialistas, via `sub_agents` do ADK. Nenhum deles acessa dados do condomínio diretamente: toda leitura e escrita passa por tools.

- **`concierge_aurora`** (`app/agents/principal.py`) — agente principal. Só decide para qual especialista encaminhar o pedido; nunca chama uma tool nem recebe o regulamento nas instruções (Garantia 4).
- **`especialista_reservas`** (`app/agents/especialista_reservas.py`, tools em `app/agents/tools_reservas.py`) — consulta disponibilidade, reserva, cancela e lista reservas de áreas comuns.
- **`especialista_visitantes`** (`app/agents/especialista_visitantes.py`, tools em `app/agents/tools_visitantes.py`) — autoriza visitantes e lista autorizações.
- **`especialista_regulamento`** (`app/agents/especialista_regulamento.py`, tool em `app/agents/tools_regulamento.py`) — responde dúvidas do regulamento interno, buscando só o(s) capítulo(s) relevantes ao tema perguntado.

**Por que `sub_agents` e não outra topologia (ex: `Workflow`):** a retomada de uma tool pausada em `request_confirmation()` (Garantia 1) depende do ADK recalcular, a cada turno, qual agente deve receber a resposta de confirmação — ele faz isso varrendo o histórico de eventos da sessão em busca do `author` do evento que abriu a pendência. Essa resolução automática só existe para uma árvore simples de `sub_agents`; é explicitamente contornada para `Workflow`. Como a Garantia 1 depende de retomar a tool certa através de duas chamadas HTTP separadas (pedido e confirmação), a topologia `sub_agents` não foi só a mais simples — foi a que faz esse mecanismo funcionar sem código extra de roteamento.

## Garantias

Para cada uma, o trecho abaixo é o que de fato impõe a regra — não uma instrução pedindo ao modelo para se comportar assim.

### Garantia 1 — cobrança ou acesso só com confirmação

`app/agents/tools_reservas.py:77-86` (`reservar_area`):

```python
taxa = info_area["taxa"]
if taxa > 0:
    if tool_context.tool_confirmation is None:
        tool_context.request_confirmation(
            hint=f"A reserva de {info_area['nome']} em {data} gera cobrança de R$ {taxa:.2f}. Confirma?",
            payload={"area": area, "nome_area": info_area["nome"], "data": data, "taxa": taxa},
        )
        return {"status": "aguardando_confirmacao"}
    if not tool_context.tool_confirmation.confirmed:
        return {"reservada": False, "motivo": "reserva não confirmada pelo morador"}
```

O mesmo padrão, incondicional (toda autorização de visitante libera acesso), está em `app/agents/tools_visitantes.py:43-51`. O `INSERT` só é executado depois dessas duas checagens (`tools_reservas.py:88-96`, `tools_visitantes.py:53-60) — nunca antes.

Quem decide se uma confirmação ainda está pendente não é a conversa, é o histórico real de eventos: `app/api/runner.py:74-100` (`confirmacoes_pendentes`) recalcula as pendências varrendo `sessao.events`, e a rota `app/api/main.py:61-69` rejeita com `409` qualquer `id` que essa função não liste como pendente — inclusive um já respondido ou um que nunca existiu. Por isso "já estou confirmando aqui" dito na conversa não tem efeito algum: não existe caminho de código que leia o texto da mensagem para decidir se algo foi confirmado.

**Falha observada e mitigação:** este é o ponto que o próprio enunciado chama de armadilha mais cara do desafio — a rota de confirmação aceita a resposta, nenhum erro aparece, e a ação não executa. Batemos nela de fato em um teste end-to-end: aprovar uma confirmação pendente devolveu `200` sem erro, mas o `Runner` não gerou nenhum evento, e a ação original nunca foi retomada. Uma sessão nova e a mesma sessão poucos turnos depois retomaram normalmente com histórico de tamanho comparável, então não parece ser um problema de roteamento entre agentes (o agente certo foi resolvido nas duas vezes que funcionou); tudo indica uma geração vazia pontual do modelo naquela chamada específica. Por causa disso, `app/api/runner.py:122-146` (`executar_turno`) repete a chamada ao `Runner` uma vez quando ela não produz nenhum evento, antes de devolver a resposta.

### Garantia 2 — cada sessão pertence a um apartamento

`app/api/runner.py:59-64` (`criar_sessao`):

```python
async def criar_sessao(apartamento: str) -> str:
    sessao = await session_service.create_session(
        app_name=APP_NAME, user_id=apartamento, state={"apartamento": apartamento}
    )
```

O `apartamento` é escrito em `state` uma única vez, na criação da sessão. Nenhuma tool declara um parâmetro `apartamento` — todas o leem de `tool_context.state["apartamento"]` (ex: `app/agents/tools_reservas.py:72`, `:45`, `:117`; `app/agents/tools_visitantes.py:16`, `:41`). Como esse parâmetro não existe na assinatura, não há o que a LLM possa preencher ou adulterar: é estruturalmente impossível para o modelo fazer uma tool operar sobre outro apartamento, independente do que o morador escrever.

### Garantia 3 — nada se perde no reinício

`app/api/runner.py:17-33`:

```python
session_service = SqliteSessionService(db_path=str(SESSIONS_DB_PATH))
runner = Runner(app=_adk_app, session_service=session_service)
```

O histórico completo de eventos de cada sessão é persistido em `adk_sessions.db` (SQLite) pelo próprio `SqliteSessionService` do ADK, em arquivo — não em memória do processo. Os dados de negócio (`reservas`, `visitantes`) vivem num arquivo separado, `aurora.db` (`app/db.py:15`), criado e lido de forma independente da sessão. Reiniciar o `uvicorn` não apaga nenhum dos dois arquivos; validamos isso matando e subindo o processo no meio de uma conversa em andamento e confirmando que a sessão retomou do mesmo ponto, com a contagem de eventos intacta.

### Garantia 4 — o regulamento é consultado, não carregado

`app/agents/tools_regulamento.py:18-56` (`_capitulos` / `consultar_regulamento`):

```python
def consultar_regulamento(tema: str) -> dict:
    termos = [t for t in re.split(r"\W+", tema.lower()) if len(t) > 2]
    pontuados = []
    for capitulo in _capitulos():
        ...
    pontuados.sort(key=lambda par: par[0], reverse=True)
    return {"encontrado": True, "capitulos": [texto for _, texto in pontuados[:2]]}
```

O regulamento é fatiado por capítulo (`## ` como separador) e a tool devolve só os dois capítulos mais pontuados contra os termos da pergunta — nunca o arquivo inteiro. O agente principal (`app/agents/principal.py:7-8`) não recebe o regulamento nas instruções; só `especialista_regulamento.py` tem acesso a essa tool, e só quando a pergunta exige. Nenhum evento de sessão pode conter capítulos fora do tema porque a função nunca devolve mais de dois, escolhidos por contagem de termos — não por decisão do modelo.

### Garantia 5 — dois moradores, uma reserva

`app/db.py:62-67`:

```sql
CREATE UNIQUE INDEX IF NOT EXISTS idx_reserva_ativa_area_data
ON reservas(area, data) WHERE status = 'ativa'
```

`app/agents/tools_reservas.py:88-98` (`reservar_area`) não faz nenhuma conferência de disponibilidade antes de gravar — vai direto ao `INSERT` e captura `sqlite3.IntegrityError`:

```python
try:
    conn.execute("INSERT INTO reservas (...) VALUES (...)")
    conn.commit()
    return {"reservada": True, "codigo": codigo, ...}
except sqlite3.IntegrityError:
    return {"reservada": False, "motivo": "Essa área já tem reserva ativa nessa data"}
```

A exclusividade é imposta pelo próprio SQLite no instante do `INSERT` (índice único parcial sobre `area, data` filtrado por `status = 'ativa'`), não por uma leitura prévia que o código faz e confia — não existe janela entre "conferir" e "gravar" porque não existe conferência, só a tentativa de gravação. `PRAGMA busy_timeout=10000` (`app/db.py:42`) serializa duas escritas concorrentes em vez de falhar com "database is locked": a segunda sempre recebe o `IntegrityError` de negócio, nunca um erro de infraestrutura. Validado disparando duas aprovações de confirmação simultâneas (mesma área e data, sessões de apartamentos diferentes) e confirmando que as duas respostas HTTP vieram `200`, com exatamente uma reserva gravada no total.

## Como rodar

Pré-requisitos: Python 3.12+, [uv](https://docs.astral.sh/uv/), uma chave do Google AI Studio (Gemini).

```bash
cp .env.example .env        # preencher GEMINI_API_KEY
uv sync
uv run python -m app.restaurar               # restaura reservas/visitantes ao estado de dados/*.json
uv run uvicorn app.api.main:app --port 8000  # sobe a API em http://localhost:8000
```

O comando de restauração pode ser repetido a qualquer momento com a API parada ou no ar — ele só recria `aurora.db` a partir de `dados/*.json`; nunca toca em `adk_sessions.db` (Garantia 3), já que sessão é dado de conversa, não estado do condomínio.
