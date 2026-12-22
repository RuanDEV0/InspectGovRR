# Plano técnico: arquitetura híbrida por temperatura (opção D)

> **Status em 16/12/2026: fases 1, 2, 6, 7 (revista) e 8 (sem webhook) implementadas; fase 3 escrita e ainda não ativada; fase 0 em medição.** Contexto e alternativas em [Propostas de arquitetura](arquitetura-propostas.md). O que já está implementado é descrito no [README](../README.md), em [Pagamentos](pagamentos.md) e em [Engenharia e operação](engenharia-e-operacao.md).

## Decisões de base (16/12/2026)

| Tema | Decisão |
| --- | --- |
| Orçamento | Gratuito: web no Render free, PostgreSQL no Neon free e agendamento no GitHub Actions (o repositório é público). |
| Regra de consulta | **Alterada:** uma página pública pode consultar a API Transparência RR, sempre pelo proxy com cache da seção 5. Nunca por chamada direta na view. |
| Lista de Pagamentos | **Revista após a primeira medição:** as linhas do ano ficam no PostgreSQL, uma cópia, publicada mês a mês. A consulta ao vivo ficou restrita a detalhes de contratos. |
| Histórico | Ano corrente comparado a um ano coletado (padrão: o anterior), no mesmo intervalo de meses. |
| Comparação | Por estado, folha, tipo de despesa e mês. Órgãos só quando o código existir nos dois anos, com aviso. Áreas ficam restritas ao ano com regra (`AREA_YEAR`). |
| Coleta geral | O job agendado e a carga inicial atualizam só as unidades. A coleta de credores fica apenas no comando manual `sync_fiplan`. |
| Domínio e CDN | Sem domínio por enquanto. Cache dentro da aplicação (banco). O Cloudflare fica como fase opcional. |
| n8n | Local, para estudo de alertas e integrações. Nenhum fluxo de produção depende dele. |

**Por que a lista mudou.** A sonda mostrou de 5 mil a 15 mil registros por mês no estado inteiro, e a lista padrão da página de Saúde tem cerca de 13,6 mil no ano: muito acima do limite de 3.000 previsto para uma consulta durante a visita. Já um ano de linhas ocupa cerca de 47 MiB com índices. Com a leitura em stream e a coleta por mês, guardar as linhas deixou de ser o problema de memória e processamento.

## 1. Visão geral

```mermaid
flowchart TB
    subgraph Agendado["run_due_jobs (hoje: scheduler · fase 3: GitHub Actions)"]
        J[Jobs incrementais<br/>stream + validação] -->|linhas por mês| DB
        J -->|JobRun| DB
    end
    subgraph Web["Gunicorn + Django"]
        V[Views] -->|Pagamentos, comparação| DB[(PostgreSQL<br/>snapshots · PaymentMonth · JobRun · cache)]
    end
    J --> F[API Transparência RR]
    U[Visitante] --> Web
    N8[n8n local] -.->|pull| ST["/api/v1/status/"]
```

| Tela | Fonte | Situação |
| --- | --- | --- |
| Pagamentos: painéis e lista | Linhas publicadas por mês | Implementado |
| Comparação entre anos | Linhas dos dois anos | Implementado |
| Aditivos e fiscais de um contrato | `ContractDetail`, renovado ao mudar o contrato ou após 30 dias | Implementado (fase 7 revista) |
| Receita, Remunerações, Diárias, lista de Contratos | Snapshots atuais, agendados como jobs | Implementado |

## 2. Cliente da fonte (implementado)

- `iter_export(path, params, max_bytes=...)` lê exportações com `ijson`, sem montar o JSON na memória. Recusa corpo que não seja lista, lista truncada e excesso de bytes.
- Perfis de timeout: `job` (60 s) e `live` (conexão 3 s, leitura 8 s), este ainda sem uso.
- Token reaproveitado na memória do processo por 23 h; um 401 renova uma vez.

## 3. Jobs agendados (implementado)

- `integrations/jobs.py` registra `unidades`, `receita`, `remuneracoes`, `contratos`, `diarias`, `pagamentos`, `pagamentos-verificacao` e `fonte-sonda`.
- `JobRun` guarda job, situação, horários, contagens e classe do erro.
- `run_due_jobs` roda uma vez o que está vencido; `run_job <nome>` força; `run_sync_scheduler` é um laço de 15 s sobre o primeiro.
- Vencido: 24 h desde o início da última execução bem-sucedida, com folga de 1/8 do intervalo, no máximo 3 h (o cron do GitHub chega a atrasar horas); depois de falha, 6 h.
- Um bloqueio consultivo por job impede execuções simultâneas. **Não funciona atrás de um pooler em modo transação:** os jobs precisam de conexão direta.
- Cache no banco (`portal_cache`), criado pela migração.

## 4. Pagamentos por mês (implementado)

- `PaymentMonth(year, month, record_count, total, fetched_at, verified_at, failed_at, failure_type)`; `Payment` aponta para o mês.
- Um mês é substituído dentro de uma transação, conferindo a contagem. Falha desfaz e marca o mês.
- O ano aparece de janeiro até o último mês publicado sem lacuna.
- `pagamentos`: meses quentes (`PAYMENTS_HOT_MONTHS=2`) e meses que faltam. `pagamentos-verificacao`: contagem de todos os fechados e recoleta de um por dia.
- A chave de cache usa a versão dos meses, então uma recoleta invalida os resumos.
- Sem tabelas de agregados nem cache de HTML por ora: em um banco local, a abertura com cache respondeu em cerca de 0,13 s. Reavaliar com a medição em produção.

Detalhes e operação em [Pagamentos](pagamentos.md).

**A observar:** a substituição diária de meses gera linhas mortas no PostgreSQL. Acompanhar o tamanho da tabela nas primeiras semanas.

## 5. Contratos: proxy ao vivo descartado (fase 7 revista)

**Decisão de 16/12/2026:** aditivos e fiscais continuam armazenados (`ContractDetail`) e não há `LiveSource`. Medição local: 2.917 contratos, detalhes com 1,6 MB, ciclo de 1.000 detalhes em cerca de 4 minutos e 917 na fila. A página de fornecedor lista os detalhes de todos os contratos dele (41 fornecedores têm mais de 10 contratos; um tem 312), o que não cabe em consultas durante a visita, e um proxy exigiria credencial da API no web, tabelas novas e revisão de privacidade dos nomes dos fiscais.

O que mudou: um detalhe só volta à fila quando o contrato muda (`signature`) ou depois de 30 dias (antes, 7). A regra de consulta ao vivo da seção de decisões fica autorizada, mas sem uso. Reavaliar se o volume de detalhes crescer ou se uma tela passar a precisar de dado que a coleta não traz. O perfil de timeout `live` do cliente continua disponível.

## 6. Comparação entre anos (implementado)

- `/pagamentos/comparar/?ano=2025` compara o ano mais recente com um ano anterior carregado (`sync_payments --year 2025`). A verificação em rodízio cobre os dois anos.
- **Mês encerrado** é o coletado ou conferido depois do seu último dia, no horário de Roraima. Só esses entram, e a página diz qual mês ficou de fora (decisão de 16/12/2026). `PaymentMonth.comparable_years()` escolhe o par.
- Total, folha, parte paga a órgãos do estado, valor por mês, tipo de despesa (`nature_code`) e órgão (`unit_code` presente nos dois anos), com diferença e variação % (`(atual − anterior) / anterior × 100`, omitida quando anterior ≤ 0). Código sem registros em um dos anos aparece como “Sem registros com este código”, não como zero.
- Sem correção pela inflação, e a página diz isso. Sem comparação por área (a regra vale só para 2026).
- Resumos em cache por versão dos meses dos dois anos. Em 16/12/2026, local: 0,73 s sem cache e 0,09 s com cache; totais, contagens e folha conferidos contra SQL independente, e as contagens dos 23 meses, contra a fonte.

## 7. Agendamento, n8n e API de leitura

### GitHub Actions (fase 3, escrita, ainda não ativada)

`.github/workflows/coletas.yml` (cron diário às 11:23 UTC, fora da hora cheia; disparo manual com a escolha de um job; uma coleta por vez, `COLETAS_ATIVAS` como chave) executa `run_due_jobs` com os secrets `DATABASE_URL_DIRECT`, `DJANGO_SECRET_KEY`, `FIPLAN_USERNAME` e `FIPLAN_PASSWORD`. Procedimento de ativação e cuidados com o log público em [README](../README.md#coletas-pelo-github-actions). Os agendamentos só rodam na branch principal, e o GitHub desativa o cron de repositório sem atividade por 60 dias (reativar em Actions ou por commit).

**Pendente:** merge na principal, secrets, deploy das migrações e 7 dias de `JobRun` com sucesso antes de remover o worker do `render.yaml`. O worker e o Actions podem coexistir.

### API de leitura e n8n (fase 8, implementada)

Três endpoints JSON (`/api/v1/status/` com token, lendo `JobSetting` gravado pelo agendador, não o ambiente do web, e alertando se o agendador ficar 2 dias sem sinal; `/api/v1/pagamentos/resumo` e `/comparacao` públicos com cache), com números derivados marcados `calculado_pelo_portal`, fonte, período e datas de coleta e conferência. O n8n local consulta o status por *pull*. **Decisões de 16/12/2026:** sem webhook de eventos (o Render não alcança um n8n local) e sem serviço n8n no Compose nem fluxos exportados, só um roteiro. Formatos, token e roteiro em [API de leitura e n8n](api-e-n8n.md).

## 8. Infraestrutura gratuita

| Item | Configuração |
| --- | --- |
| Render free (web) | `WEB_CONCURRENCY=2`; dorme após 15 min sem tráfego. |
| Neon free | Pooler para o web e URL direta para os jobs. Meta: banco abaixo de 200 MB; conferir o limite vigente. |
| GitHub Actions | Repositório público; conferir a política vigente de minutos. |
| Variáveis | Em uso: `PAYMENTS_HOT_MONTHS`, `FIPLAN_SOURCE_PROBE_ENABLED`, `STATUS_API_TOKEN`. Só no GitHub (secrets e variáveis do repositório): `DATABASE_URL_DIRECT`, `COLETAS_ATIVAS`. |

## 9. Fases

| Fase | Entrega | Situação / critério de aceite |
| --- | --- | --- |
| **0. Medição** | Job `fonte-sonda` e `sondar_fonte` | **Em andamento desde 16/12/2026.** Aceite: 2 a 3 semanas de série; relatório de quais meses mudam e da latência. Depois, desligar a flag e decidir a frequência do rodízio. |
| **1. Fundação** | Stream, timeouts, token, `JobRun`, jobs, cache no banco | **Implementada.** O stream cobre só Pagamentos; Diárias e Contratos têm limite de bytes e checagem de lista, mas ainda montam o JSON inteiro (decisão de 16/12/2026; o peso sai do Render quando as coletas passarem ao GitHub Actions). |
| **2. Pagamentos por mês** | `PaymentMonth`, coleta incremental e verificação | **Implementada.** Falta a migração em produção e medir a latência lá. |
| **3. Agendamento externo** | Workflow do Actions, `DATABASE_URL_DIRECT`, worker desligado | **Workflow escrito e testado como arquivo; falta ativar.** Aceite: 7 dias de `JobRun` com sucesso sem worker. |
| ~~4. Proxy e lista ao vivo~~ | — | Cancelada pela decisão sobre a lista; o proxy passou para a fase 7. |
| ~~5. Regra e documentação~~ | — | Cada fase atualiza os próprios documentos. |
| **6. Comparação entre anos** | Carga de 2025 e `/pagamentos/comparar/` | **Implementada.** Números conferidos contra as contagens mensais; texto revisado com [Produto e linguagem](produto-e-linguagem.md). Falta a carga de 2025 em produção. |
| **7. Contratos ao vivo** | ~~`LiveSource` para aditivos e fiscais~~ | **Revista:** proxy descartado; detalhes armazenados renovados a cada 30 dias. |
| **8. Integrações** | API de leitura e roteiro de fluxos n8n | **Implementada, sem webhook e sem fluxos exportados.** Falta provar o alerta do n8n com uma falha simulada (roteiro em [API de leitura e n8n](api-e-n8n.md)). |

## 10. Medições e riscos

Medições locais de 16/12/2026, com uma execução de cada:

| Coleta | Tempo | Pico de memória do processo |
| --- | --- | --- |
| Ano inteiro, código anterior (rodava todo dia) | 208 s | 159 MiB |
| Ano inteiro, com stream | 251 s | 101 MiB |
| Job diário (2 meses) | 33 s | 96 MiB |
| Verificação (10 meses fechados, 1 recoletado) | 10 s | 74 MiB |
| Ano de 2025 inteiro (110.031 registros) | 241 s | 137 MiB |
| Verificação (22 meses fechados, 5 recoletados) | 83 s | 109 MiB |

Na primeira série da sonda, a contagem respondeu com p50 de 0,48 s e p95 de 1,06 s. A fonte respeitou os filtros de órgão, natureza e credor; `nomeCredor` é busca parcial, sem diferenciar maiúsculas.

- **Tamanho do banco:** dois anos de Pagamentos ocupam 116 MB na tabela e 151 MB no banco local (cerca de 570 bytes por linha). Um terceiro ano ultrapassa a meta de 200 MB: decidir a retenção antes de 2027.
- **Meses fechados mudam:** a verificação de 16/12/2026 achou registros novos em 4 meses de 2026 (maio, agosto, setembro e outubro) em relação à coleta de 12/11. A contagem diária é necessária, e a série da fase 0 mostrará por quanto tempo isso continua.
- **Deploy da migração de Pagamentos (decisão de 16/12/2026):** entre o `migrate`, que remove `PaymentSnapshot`, e o web novo assumir, o web antigo responde 500 na home e em `/pagamentos/` (o `/healthz/` continua 200). Aceita-se a janela: publique em horário de pouco acesso. A migração descarta linhas sem mês gravadas por um worker antigo, para não travar o deploy. A migração preserva o aviso de atualização não concluída.
- **Cache entre deploys:** a chave leva o commit do Render (`RENDER_GIT_COMMIT`), então um deploy não serve resumos montados pelo código anterior.
- **Leitura durante a troca de um mês:** uma requisição que faz várias consultas pode, por instantes, misturar a versão antiga e a nova de um mês trocado no meio. Sem tratamento por ora.
- **Limites da fonte:** sem SLA nem limite de taxa documentados. Vale perguntar à CGE (`transparencia@transparencia.rr.gov.br`).
- **Render free:** o boot após o sono atrasa a primeira visita.
