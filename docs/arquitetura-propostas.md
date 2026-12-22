# Propostas de arquitetura para reduzir memória e processamento

> **Status: opção D escolhida em 16/12/2026; detalhamento em [Plano técnico da opção D](plano-tecnico-opcao-d.md).** Este documento registra o estudo; o plano técnico diz o que já foi implementado e o que mudou depois. As regras em vigor estão em [Engenharia e operação](engenharia-e-operacao.md). Os limites de planos gratuitos citados aqui mudam com frequência: confira cada um antes de escolher.

## Decisões já tomadas (16/12/2026)

| Pergunta | Decisão |
| --- | --- |
| Orçamento | Gratuito ou mínimo. |
| Consulta direta à fonte | Aceita como padrão, combinada com agregados pré-calculados (modelo híbrido). Isso **altera a regra atual** “a página pública não chama a API externa”. |
| Histórico | Comparar o ano corrente com **um** outro ano escolhido (por exemplo, o anterior). Não é preciso manter todos os anos detalhados. |
| n8n | Orquestrar coletas, enviar alertas e distribuir dados já publicados para outros serviços. |

## 1. Diagnóstico: onde está o custo hoje

O fluxo atual baixa a exportação completa, normaliza tudo em Python, grava as linhas brutas no PostgreSQL e calcula os resumos a cada visita. Os pontos abaixo foram lidos no código. As medições foram feitas com dados sintéticos e servem como **ordem de grandeza**, não como medida de produção.

| # | Ponto | Onde | Efeito |
| --- | --- | --- | --- |
| 1 | A exportação mensal inteira fica em memória em três cópias: bytes, dicts com `Decimal` e objetos `Payment` do ORM. | `FiplanClient.get_payments_export`, `pagamentos/services.py:collect_month` | Medição sintética: o `json.loads` sozinho usa **~3,3× o tamanho do JSON** (22 MiB → 73 MiB). Somando bytes e instâncias do ORM, um mês perto do limite de 32 MiB pode passar de 150 MiB no worker. Diárias (~17 MB) segue o mesmo padrão. |
| 2 | O ano inteiro é baixado de novo todos os dias, inclusive os meses já fechados. | `sync_payments` (janeiro até o mês atual) | ~6 min e 81 mil linhas em novembro. O custo cresce até dezembro e se repete diariamente sem trazer dado novo para os meses fechados. |
| 3 | Dois conjuntos completos convivem no banco e há um `DELETE` em massa a cada coleta. | `publish()` mantém o conjunto anterior | Dobra o espaço de Pagamentos e gera *bloat* e trabalho de `VACUUM`. Isso pesa em bancos gratuitos de 0,5 GB. |
| 4 | Os resumos são agregações (`SUM`/`COUNT`/`GROUP BY`) sobre as linhas brutas, recalculadas a cada combinação de filtro. | `pagamentos/views.py:build_insight`, `landing` | Uma abertura dispara vários `GROUP BY` sobre ~80 mil linhas. Os drill-downs por órgão e natureza também. |
| 5 | O cache é `LocMemCache` (padrão do Django, sem `CACHES` em `settings.py`). | `cache.get_or_set` nas views | Cada worker do Gunicorn (2) calcula e guarda a própria cópia. Ela se perde a cada reinício, e o web gratuito dorme após 15 min. |
| 6 | As coletas rodam em série em um único processo que fica sempre ligado. | `run_sync_scheduler` | Exige um worker pago 24 h por dia para trabalhar alguns minutos por dia. |

**Conclusão:** o volume não é grande (dezenas de milhares de linhas por ano). O custo vem de **repetir trabalho**: baixar o que não mudou, guardar duas vezes, recalcular a cada visita e manter um processo ocioso ligado.

## 2. O que a API permite (Swagger conferido em 16/12/2026)

- 142 caminhos, OAuth2 `client_credentials`, token válido por 24 h. O cliente atual pede um token novo a cada coleta. Ele pode ser reaproveitado.
- As respostas trazem `cache-control: no-store` e nenhum `ETag` ou `Last-Modified`. **O cache é responsabilidade nossa.**
- Não há filtro por data de atualização. A menor unidade de recorte incremental é **o mês** (`anoInicio/mesInicio/anoFinal/mesFinal`).
- `/api/v1/pagamento` filtra por órgão, natureza, tipo, credor e número, mas **não aceita ordenação**. Paginar ao vivo pode repetir ou perder registros, como já foi observado em Diárias. Para listas ao vivo, use a exportação `/json` **filtrada** (pequena) e ordene e pagine no portal.
- Existem endpoints agregados (`totais`, `totais-por-ano`, `top-*`, `total-por-ano-uo`), mas `top-valor-total-pagamento` retornou HTTP 400 nos testes de Pagamentos. Cada agregado precisa ser conferido antes de ser usado ao vivo.
- O SLA, os limites de taxa e o horário de atualização da fonte **não são documentados**. Isso é a principal incerteza das opções que consultam ao vivo.

## 3. Princípio comum: a “temperatura” do dado

Todas as propostas abaixo partem da mesma classificação. Ela substitui a regra “baixar tudo todo dia”.

| Temperatura | Exemplo | Muda? | Tratamento |
| --- | --- | --- | --- |
| **Quente** | Mês corrente e mês anterior | Sim, diariamente | Consulta ao vivo com cache curto **ou** coleta incremental frequente. |
| **Morno** | Meses fechados do ano corrente | Raramente (estornos e lançamentos tardios ainda não medidos) | Agregados pré-calculados. Conferir contagem e soma uma vez por semana. |
| **Frio** | Ano de comparação já encerrado | Quase nunca | Agregados imutáveis em arquivo, gerados uma vez e revalidados uma vez por mês. |

**Pendência de dado:** ainda não sabemos se meses fechados mudam na fonte, nem com que frequência. A primeira tarefa de qualquer opção é medir isso: comparar contagem e soma por mês por 2 a 3 semanas. O resultado define os TTLs de verdade.

## 4. As arquiteturas

### A. Django enxuto: coleta incremental e tabelas de agregados

É a evolução direta do que já existe. Mantém o PostgreSQL e a regra “a página não chama a API”.

```mermaid
flowchart LR
    GH[GitHub Actions cron<br/>ou n8n] -->|manage.py sync_* --incremental| J[Job efêmero]
    J -->|stream JSON por mês| F[API Transparência RR]
    J -->|COPY em staging + agregação SQL| DB[(PostgreSQL<br/>linhas do ano corrente<br/>+ tabelas de agregados)]
    U[Visitante] --> CDN[Cloudflare<br/>cache de HTML]
    CDN --> W[Django web] -->|lê agregados| DB
    W --> C[(Cache em banco<br/>compartilhado)]
```

- **Coleta:** apenas os meses quentes são baixados todo dia. A exportação é lida em *stream* (`ijson`), sem carregar o mês inteiro, e gravada com `COPY` em uma tabela de staging. O SQL valida e publica.
- **Publicação por mês, não por ano:** troca-se a partição do mês. Assim não é preciso manter o ano anterior inteiro em paralelo nem fazer `DELETE` em massa (`TRUNCATE` de partição ou troca de `snapshot_id` por mês).
- **Agregados:** uma tabela `payment_month_agg(ano, mês, órgão, natureza, tipo, tipo_credor, modalidade_91) → soma, contagem` com alguns milhares de linhas em vez de 80 mil, e listas Top-N prontas por recorte. As views leem essas tabelas, e os `GROUP BY` saem do caminho da requisição.
- **Ano de comparação:** guarda **só os agregados**, sem as linhas brutas.
- **Cache:** `DatabaseCache` ou `FileBasedCache` compartilhado entre os workers e `Cache-Control: public, s-maxage` nas páginas, para que a CDN sirva o HTML sem acordar o Django.
- **Grátis:** web no Render free, Neon ou Supabase free e GitHub Actions como agendador, que não exige worker 24 h.
- **Prós:** menor risco, reaproveita os testes e o código. A conferência de contagem e soma continua igual.
- **Contras:** o portal ainda guarda as linhas brutas do ano corrente para o drill-down até o registro. O banco gratuito continua sendo o limite de espaço.

### B. Arquivos colunares: Parquet e DuckDB (“lago de dados” pequeno)

Separa armazenamento de computação. Os dados viram arquivos imutáveis, e o banco relacional fica opcional.

```mermaid
flowchart LR
    GH[GitHub Actions / n8n] --> J[Job efêmero]
    J -->|stream| F[API Transparência RR]
    J -->|Parquet por módulo/ano/mês<br/>+ JSON de agregados| R[(Cloudflare R2<br/>ou GitHub Releases)]
    U[Visitante] --> CDN[Cloudflare] --> W[Django web]
    W -->|DuckDB lê só as colunas<br/>e partições necessárias| R
    W -->|agregados prontos| R
```

- **Coleta:** escreve `pagamentos/ano=2026/mes=11.parquet`. O Parquet comprime de 5 a 10 vezes em relação ao JSON (estimativa, a medir). Um ano de Pagamentos deve caber em poucos MB.
- **Consulta:** o DuckDB lê apenas as colunas e partições do filtro, em streaming, com pouca memória. Os agregados vêm em JSON pequeno, gerado junto.
- **Ano de comparação:** um ano fechado vira uma partição imutável, sem custo de banco.
- **Integrações:** os mesmos arquivos podem ser oferecidos como **dados abertos** para download (Parquet/CSV), o que facilita o uso por outras aplicações, notebooks e BI.
- **Grátis:** R2 (sem custo de saída), GitHub Actions e web no Render free. O PostgreSQL fica só para admin e metadados, ou sai de cena.
- **Prós:** o menor uso de memória e de banco entre as opções, publicação atômica natural (troca do arquivo de manifesto) e versionamento dos dados.
- **Contras:** reescreve a camada de leitura das views (ORM → SQL DuckDB). O admin do Django perde parte da utilidade. Nova dependência (`duckdb`, ~50 MB na imagem).

### C. Proxy ao vivo com cache (BFF)

O portal vira um *backend-for-frontend*: consulta a fonte quando alguém pede e guarda a resposta já normalizada.

```mermaid
flowchart LR
    U[Visitante] --> CDN[Cloudflare<br/>HTML em cache] --> W[Django BFF]
    W -->|1. procura| K[(Cache<br/>Postgres ou Upstash Redis)]
    W -->|2. miss/expirado:<br/>single-flight| F[API Transparência RR]
    F --> N[Normaliza e remove<br/>dados pessoais] --> K
    W -.->|fonte fora do ar| S[Serve última<br/>versão válida + aviso]
```

- **Chave de cache:** endpoint + parâmetros normalizados por uma lista permitida. Nunca guardar o payload bruto: só o resultado normalizado e sem CPF nem `descPagamento`, como hoje.
- **TTL por temperatura:** ano fechado 30 dias, mês fechado 7 dias, mês corrente 1 a 6 h. Usar *stale-while-revalidate*: serve o valor antigo e atualiza em segundo plano.
- **Proteções obrigatórias:** *single-flight* (um lock por chave, para que 50 visitas simultâneas não gerem 50 chamadas), *circuit breaker* (depois de N falhas, parar de chamar por alguns minutos), timeout curto na requisição da página (por exemplo 8 s), cache negativo curto e token OAuth compartilhado e reaproveitado por 24 h.
- **Listas de registros:** use a exportação `/json` **com filtros** (órgão + mês + natureza), que é pequena, e ordene e pagine no portal. Não use `page/size` da fonte, pela falta de ordenação estável.
- **Grátis:** web no Render free e Upstash Redis free (ou `DatabaseCache` no Neon). Quase não há coleta agendada.
- **Prós:** armazenamento mínimo, dado sempre atual e um novo tema exige menos modelagem.
- **Contras:** depende da disponibilidade, latência e limites desconhecidos da fonte. A primeira visita é lenta e, no Render free, soma-se o tempo de acordar o serviço. **A conferência de contagem e soma antes de publicar deixa de existir** para o que vem ao vivo. Agregados que exigem o ano inteiro (Top-N de recebedores, “de cada R$ 100”) continuam precisando baixar o período completo e caem na mesma memória do item 1 se forem calculados na requisição.

### D. Híbrida por temperatura (recomendada)

Combina A, B e C de acordo com a decisão de usar o modo ao vivo **e** os agregados.

```mermaid
flowchart TB
    subgraph Agendado["Agendado (GitHub Actions ou n8n)"]
        J[Job incremental<br/>stream + validação] -->|agregados mornos| DB[(PostgreSQL pequeno<br/>agregados do ano corrente<br/>+ metadados e auditoria)]
        J -->|ano fechado, uma vez| R[(R2: agregados frios<br/>+ Parquet aberto)]
        J -->|evento publicado| N8[n8n]
    end
    U[Visitante] --> CDN[Cloudflare] --> W[Django]
    W -->|painéis e comparações| DB
    W -->|ano de comparação| R
    W -->|drill-down até o registro<br/>e mês corrente| P[Proxy ao vivo + cache<br/>single-flight, SWR, fallback]
    P --> F[API Transparência RR]
    N8 -->|alertas e integrações| X[Telegram / e-mail / Sheets / webhooks]
```

| Tela | Fonte do dado | Rótulo para a pessoa |
| --- | --- | --- |
| Abertura, painéis por área, “de cada R$ 100”, valor por mês | Agregados pré-calculados e conferidos (A) | “Dados conferidos em [data]” |
| Comparação “ano X × ano corrente” | Agregados frios em arquivo (B) + mornos (A) | Período de cada ano lado a lado. Fórmula da variação explícita, por ser cálculo do portal. |
| Lista de registros de um órgão, natureza ou credor | Proxy ao vivo com exportação filtrada (C) | “Consulta direta à fonte em [hora]; sem conferência do portal” |
| Fonte indisponível | Último valor válido do cache | Mensagem `DADOS-003`, já prevista |

**Por que esta opção:**

1. Os números de abertura, que são os mais vistos, continuam conferidos e atômicos, preservando a regra de “não publicar conjunto parcial como completo”.
2. As linhas brutas deixam de ser armazenadas. O banco guarda só agregados, auditoria e cache, e cabe com folga no plano gratuito.
3. O ao vivo fica restrito a consultas pequenas e filtradas, que são o tipo de chamada que a fonte responde bem.
4. Nenhum processo precisa ficar ligado 24 h.

## 5. Comparação

Notas de 1 (pior) a 5 (melhor), por julgamento qualitativo, ainda sem medição em produção.

| Critério | A. Enxuto | B. Parquet | C. Ao vivo | D. Híbrida |
| --- | :-: | :-: | :-: | :-: |
| Memória na coleta | 4 | 5 | 5 (quase não coleta) | 4 |
| CPU por visita | 4 | 4 | 3 | 4 |
| Espaço em banco | 2 | 5 | 5 | 4 |
| Cabe no gratuito | 4 | 5 | 4 | 4 |
| Dados conferidos antes de exibir | 5 | 5 | 1 | 4 |
| Atualidade | 3 | 3 | 5 | 4 |
| Independência da disponibilidade da fonte | 5 | 5 | 1 | 4 |
| Esforço de migração | baixo | alto | médio | médio |
| Facilidade para integrar outros sistemas | 3 | 5 | 2 | 5 |

## 6. Onde o n8n entra (e onde não entra)

**Compensa:**

- **Orquestração com retentativa:** um Schedule Trigger dispara cada coleta. Para não criar rota pública no Django (o app `integrations` não tem URLs, por regra de segurança), o n8n chama a API do GitHub (`workflow_dispatch`) e o job roda no Actions com os segredos de lá. O n8n não precisa das credenciais da API Transparência RR.
- **Alertas:** o job termina e envia um webhook ao n8n com módulo, período, contagens, etapa e resultado, sem dados pessoais e sem URL com parâmetros. O n8n roteia para Telegram, Discord ou e-mail e escala quando um módulo falha duas vezes seguidas.
- **Distribuição de dados publicados:** a partir do evento “snapshot publicado”, o n8n lê a API pública do próprio portal (seção 7) e alimenta Google Sheets, newsletter de “contratos que vencem em 30 dias”, bot ou webhooks de parceiros. Cada integração nova vira um fluxo visual, sem deploy do Django.
- **Monitor da fonte:** um ping periódico em `build-info` e em um endpoint leve com token, que registra latência e disponibilidade. Isso responde a principal incerteza da opção C.

**Não compensa:**

- **ETL dentro do n8n:** exportações de 17 a 32 MB passam pela memória do n8n (os itens de cada nó ficam em memória e na base de execuções). As regras de validação, privacidade e publicação atômica, que hoje têm testes em Python, seriam duplicadas em nós visuais sem esses testes.
- **Ser o cache ou o proxy ao vivo:** isso aumenta a latência e cria mais um ponto de falha no caminho da visita.

**Hospedagem gratuita do n8n:** a Community Edition auto-hospedada é gratuita, mas precisa de uma máquina ligada para que os gatilhos agendados funcionem. Um serviço free que dorme, como o Render, não serve. Opções: a sua máquina, para estudar; uma VM *Always Free* (por exemplo Oracle Cloud), que também poderia hospedar o web e o banco e eliminar outros limites; ou nenhum n8n em produção, com o GitHub Actions cuidando só do agendamento. **Conferir a licença (Sustainable Use License) e os limites atuais antes de decidir.**

## 7. Integração com outras aplicações

Qualquer opção escolhida ganha com estas peças, que são independentes da arquitetura:

1. **API pública de leitura do portal** (`/api/v1/...`, só GET, JSON): expõe agregados e listas já tratadas, com `fonte`, `periodo`, `atualizado_em` e `calculado_pelo_portal: true` nos campos derivados, para não confundir cálculo com dado da fonte. É o contrato estável para n8n, apps e parceiros.
2. **Eventos de publicação:** um webhook assinado (HMAC) a cada snapshot publicado ou falho. É o gatilho do n8n e de outros consumidores.
3. **Dados abertos:** Parquet e CSV por módulo e período (opção B ou D), com dicionário de dados.
4. **Adaptadores de fonte:** `integrations/<fonte>/client.py` só faz HTTP, e cada módulo declara extrair → validar → normalizar → agregar → publicar → notificar. Uma fonte nova, como a população do IBGE (pendência de Pagamentos), entra como outro adaptador sem tocar nas views.

## 8. Caminho de migração sugerido (para a opção D)

Cada fase entrega valor sozinha e pode parar ali.

| Fase | Entrega | Mede |
| --- | --- | --- |
| 0 | Script de medição: contagem e soma por mês de Pagamentos, Diárias e Contratos, todo dia, por 2 a 3 semanas. Monitor de latência da fonte. | Quais meses mudam depois de fechados. Latência e erros da API. |
| 1 | `CACHES` compartilhado + `Cache-Control` nas páginas + reaproveitamento do token. Coleta em *stream* (`ijson`) e `COPY`. | Pico de memória da coleta. Tempo de resposta com e sem cache. |
| 2 | Tabelas de agregados de Pagamentos. Views lendo agregados. Coleta incremental só dos meses quentes. | Linhas e espaço no banco. Tempo de coleta diária. |
| 3 | Agendamento por GitHub Actions. Desligar o worker 24 h. Webhook de evento para o n8n (alertas). | Custo mensal. Falhas detectadas. |
| 4 | Ano de comparação em arquivo (R2). Tela de comparação. | Tamanho dos arquivos. Tempo de abertura. |
| 5 | Proxy ao vivo para drill-down de registros, com single-flight, SWR e fallback. Remover as linhas brutas do banco. | Taxa de acerto do cache. Chamadas por dia à fonte. |
| 6 | API pública de leitura e fluxos de distribuição no n8n. | Consumidores e uso. |

## 9. Riscos e pendências abertas

- **Mudança de regra:** adotar C ou D exige atualizar [Engenharia e operação](engenharia-e-operacao.md) (“A página pública não chama a API externa”) e o critério de teste “Confirme que a view não chama a API externa”. Nas telas ao vivo, ele passa a ser “confirme que a view usa o proxy com cache, timeout e fallback”.
- **Privacidade:** o cache ao vivo não pode guardar resposta bruta, já que a fonte envia CPF mascarado e `descPagamento`. O cache precisa de TTL e de uma política de retenção revisada em [Dados e privacidade](dados-e-privacidade.md). Logs do proxy não podem registrar URL com parâmetros de credor.
- **Credencial única:** todas as consultas ao vivo usam a mesma credencial do portal. Um pico de tráfego pode gerar bloqueio na fonte. O single-flight e a CDN reduzem esse risco, mas não o eliminam. Pode valer consultar a CGE sobre limites de uso.
- **Agregados da fonte:** não usar endpoints `totais`/`top-*` ao vivo antes de conferi-los contra a soma dos registros (já houve HTTP 400 em Pagamentos).
- **Planos gratuitos:** dormir após inatividade (Render), expirar bancos ou pausar projetos inativos e limites de comandos (Redis gerenciado) podem mudar. Revalide antes da fase 3.
- **Medições:** os números de memória da seção 1 vêm de dados sintéticos. Repita com a exportação real (fase 0 e 1) antes de citar valores em outro documento.
