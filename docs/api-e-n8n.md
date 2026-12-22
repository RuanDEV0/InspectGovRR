# API de leitura e n8n

**Estado atual (16/12/2026): implementada.** Os três endpoints leem só o banco; nenhum deles consulta a API Transparência RR. Webhooks de eventos **não** foram implementados: um n8n local não é alcançável pelo Render, então os fluxos consultam a API (*pull*).

## Princípios

- Todo número derivado é um cálculo do InspectGovRR e vem marcado `origem.valor = "calculado_pelo_portal"`, com a fórmula em `formulas`. Nenhum campo deve ser lido como dado bruto da API Fiplan.
- Valores em reais são **textos decimais** com ponto (`"8359904239.03"`), para não perder centavos. Datas são ISO 8601 em UTC.
- Respostas trazem `fonte`, `periodo` (ou meses comparados), `coletado_em` e `conferido_em`. `coletado_em` é a coleta mais antiga entre os meses incluídos; `conferido_em`, a conferência de contagem mais antiga entre eles (a conferência não detecta valor alterado sem mudança de quantidade).
- Todo número nas respostas de Pagamentos, inclusive contagens, é cálculo do portal sobre os registros; a marca `origem` vale para a resposta inteira.
- Sem dados pessoais: só somas por mês, tipo de despesa e órgão.
- A barra final das rotas é opcional.

## Endpoints

| Rota | Acesso | Resposta |
| --- | --- | --- |
| `GET /api/v1/pagamentos/resumo?ano=2026` | Público, `Cache-Control: public, max-age=3600` | Total, pagamentos registrados, folha (valor e de cada R$ 100), parte paga a órgãos do estado, valor por mês e os 10 maiores tipos de despesa. Sem `ano`, usa o mais recente. `mes_final_em_andamento` avisa quando o último mês ainda não terminou. |
| `GET /api/v1/pagamentos/comparacao?ano=2025` | Público, com o mesmo cache | O ano mais recente contra o ano de referência (`ano`; padrão: o imediatamente anterior), nos meses encerrados dos dois. Traz diferença e variação percentual **com sinal** (atual − referência; `sentido` repete o sinal em palavras), com variação nula quando a referência é zero ou negativa, para total, folha, parte paga a órgãos do estado, meses, tipos de despesa e órgãos presentes nos dois anos; `avisos` explica os meses que ficaram de fora. Regras em [Pagamentos](pagamentos.md#comparação-entre-anos). |
| `GET /api/v1/status/` | Token | Situação de cada coleta (`habilitada`, `situacao`, horários, `tipo_de_erro`, `atrasada`, `com_problema`), o sinal do agendador (`agendador.ultimo_sinal_em`, `sem_sinal`), meses de Pagamentos com falha e `ok` geral. |

Erros têm o formato `{"erro": "CÓDIGO", "mensagem": "..."}`: `PAGAMENTOS-FILTRO` e `COMPARACAO-FILTRO` (400), `DADOS-001` e `DADOS-004` (404, sem dados ou sem dois anos para comparar) e `STATUS-401`.

### Status e token

Defina `STATUS_API_TOKEN` (24 caracteres ou mais; gere com `python -c "import secrets; print(secrets.token_urlsafe(32))"`). Sem ele, ou com um valor curto, `/api/v1/status/` responde 404. Envie `Authorization: Bearer <token>` **somente pelo cabeçalho e por HTTPS**: um token na URL (`?token=`) é recusado, mas a URL vai para os logs do servidor. O token é comparado em tempo constante e não aparece em respostas; guarde-o como segredo no Render e no n8n.

`habilitada` e o intervalo **não** vêm do ambiente do web (que não tem as flags do agendador), mas do que o agendador (`run_due_jobs`, no worker ou no GitHub Actions) gravou em `JobSetting` na última passada; ele regrava a cada hora ou quando algo muda. Se nenhum sinal chegou nos últimos 2 dias, `agendador.sem_sinal` fica verdadeiro e `ok` falso: isso cobre worker parado e cron do GitHub desativado. Uma coleta é `atrasada` quando está habilitada e o último sucesso é anterior a duas vezes o seu intervalo (ou nunca houve). `com_problema` junta falha na última execução e atraso. `ok` só é verdadeiro com sinal recente, sem problema em coleta habilitada e sem mês de Pagamentos com falha. O status expõe o nome da classe do erro (por exemplo `ConnectError`), nunca a mensagem, URL ou parâmetro.

```bash
curl -s -H "Authorization: Bearer $STATUS_API_TOKEN" https://SEU-SERVICO.onrender.com/api/v1/status/
curl -s "https://SEU-SERVICO.onrender.com/api/v1/pagamentos/resumo?ano=2026"
```

## Roteiro no n8n (local, para estudo)

Nada em produção depende do n8n. Para subir uma instância local, use o comando da [documentação do n8n](https://docs.n8n.io/hosting/installation/docker/) (`docker run -it --rm -p 5678:5678 -v n8n_data:/home/node/.n8n docker.n8n.io/n8nio/n8n`) e abra `http://localhost:5678`. Para testar com o Compose de desenvolvimento, o portal fica em `http://localhost:8000` (porta `WEB_HOST_PORT`); de dentro do contêiner do n8n, use `http://host.docker.internal:8000`, acrescente `--add-host=host.docker.internal:host-gateway` ao `docker run` (Linux) e inclua `host.docker.internal` em `DJANGO_ALLOWED_HOSTS` no `.env`, senão o portal responde 400.

**Fluxo 1: alerta de coleta (a cada 15 minutos)**

1. *Schedule Trigger*: a cada 15 minutos.
2. *HTTP Request*: `GET {portal}/api/v1/status/`, autenticação *Header Auth* com nome `Authorization` e valor `Bearer <token>` (crie como credencial, não no texto do nó). Em *Options → Response*, ative *Include Response Headers and Status* e *Never Error*; o corpo passa a ficar em `$json.body` e o código HTTP em `$json.statusCode`.
3. *IF*: alerta quando `{{ $json.statusCode }}` não for 200 (token errado, portal fora do ar) ou quando `{{ $json.body.ok }}` for falso.
4. Ramo verdadeiro: Telegram, e-mail ou Discord com `body.coletas` filtradas por `com_problema` (nome, `situacao`, `tipo_de_erro`, `ultimo_sucesso_em`).
5. Opcional: *Remove Duplicates* para não repetir o mesmo alerta a cada 15 minutos.

Teste simulando falha, em duas etapas para provar que foi a falha que disparou o alerta: com `FIPLAN_PAYMENTS_AUTO_SYNC_ENABLED=True` no agendador (rode `python manage.py run_due_jobs` uma vez para ele gravar o sinal), crie primeiro uma execução bem-sucedida para `pagamentos` **e** `pagamentos-verificacao` (`JobRun.objects.create(job=..., status='success')`; a flag liga os dois) e confirme que o fluxo **não** alerta; depois crie `JobRun.objects.create(job='pagamentos', status='failed', error_type='ConnectError')` e confirme o alerta. Apague os registros ao final. Um job nunca executado já conta como atrasado.

**Fluxo 2: resumo para planilha (diário)**

1. *Schedule Trigger*: uma vez por dia, depois da coleta.
2. *HTTP Request*: `GET {portal}/api/v1/pagamentos/resumo` (sem autenticação).
3. *Set*: monte uma linha com `periodo.ano`, `periodo.mes_final`, `total`, `folha.valor`, `conferido_em`.
4. *Google Sheets* ou *Microsoft Excel*: *Append row*. Mantenha na planilha a nota “números calculados pelo InspectGovRR a partir da API Transparência RR”.

**Cuidados:** o plano gratuito do Render dorme após 15 minutos sem tráfego e o primeiro acesso demora; o fluxo 1 mantém o web acordado e **também** gasta as horas gratuitas do serviço. Se isso importar, aumente o intervalo. Não use o n8n para coletar da fonte: a validação das exportações continua em Python.

## Pendências

- Webhook de eventos ao fim de cada coleta (POST assinado com HMAC-SHA256): só faz sentido com n8n hospedado ou túnel.
- Fluxos exportados em JSON e um serviço n8n no Compose: não incluídos por decisão de 16/12/2026.
