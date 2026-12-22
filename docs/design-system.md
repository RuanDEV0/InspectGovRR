# Interface do portal

O portal usa templates Django, HTML semântico e CSS padrão, sem framework. O visual segue uma linguagem clara e “aérea”: superfícies em névoa esverdeada, tipografia Inter com espaçamento negativo, botões com gradiente e relevo e header translúcido. Os verdes vêm da logo. O público é o cidadão comum.

Este documento é o padrão para telas novas e mudadas. **Antes de criar um template ou uma classe, procure no catálogo.** O que faltar é criado em `templates/components/ui/` e registrado aqui no mesmo trabalho (regra UI-1).

## Princípios

1. **Pergunta antes do termo técnico.** O `h1` é a pergunta que a pessoa faria; o nome do tema fica acima. O termo oficial aparece em “Como ler” e no link para `/entenda/`.
2. **Resumo antes do detalhe.** Primeiro o número e a divisão; a lista completa é pedida.
3. **Primeiro em 320 px.** O desktop só acrescenta colunas.
4. **Funciona sem JavaScript.** Filtros são formulários GET, recolhíveis são `<details>`, e abas são links.
5. **Cálculo do portal é identificado.** Soma, percentual ou agrupamento nosso nunca aparece como campo da API.
6. **Ausência não é zero.** “R$ 0,00” e “não informado” são textos diferentes.
7. **Cor nunca é o único sinal.** Toda barra, fatia ou estado tem rótulo ou número ao lado.
8. **Sem acusação.** Selo de alerta só para situação que pede atenção (contrato vencendo, diária não paga), nunca para fatia, posição ou quantidade de vínculos.
9. **Alvo de 44 px** e foco visível em tudo que se toca.
10. **Dinheiro com período e unidade.** O valor curto (“R$ 11,98 bilhões”) vem com o exato por perto.

## Anatomia da página

As páginas de tema e `/entenda/` estendem `templates/module.html`.

| Ordem no celular | Bloco | O que vai | No desktop (acima de 1020 px) |
| --- | --- | --- | --- |
| 1 | `hero` | Ícone e nome do tema, a pergunta, período e atualização. Sem descrição nem “Nome oficial”. | Largura toda |
| 1b | `bar` | Opcional: a trilha do recorte, em uma `.module-bar` fixa sob o header. No celular ela substitui o índice. | Largura toda, fixa |
| 2 | `nav` | Índice das seções que existem na página | Coluna lateral, fixo, depois de “Como ler” e dos termos |
| 3 | `read` | **Uma** frase que muda a leitura, com o link “Como ler” | Coluna principal |
| 4 | `body` | Recorte, números e seções, nesta ordem. Cada seção responde uma pergunta. | Coluna principal |
| 5 | `how` | “Como ler esta página”: cálculo, limites, nome na fonte, conferência | Coluna lateral |
| 6 | `terms` | Termos desta página | Coluna lateral |

A view envia: `read` (texto), `nav` (lista de pares rótulo e âncora), `glossary` (`terms(...)`), `how` (`source_name`, `updated_at`, `verified_at`), `period`, `updated_at` e `status`. Sem `nav`, `read`, `how` ou `glossary`, o bloco correspondente não aparece: uma página sem dados não mostra índice nem faixa de leitura.

```django
{% extends 'module.html' %}
{% load static portal %}
{% block title %}Novo tema · Transparência Cidadã{% endblock %}
{% block css %}<link rel="stylesheet" href="{% static 'novo/index.css' %}">{% endblock %}
{% block body %}
<section id="resumo" aria-labelledby="summary-title">
    {% include 'components/ui/section-heading.html' with heading_id='summary-title' title='Pergunta que a seção responde' only %}
    {% include 'components/ui/figures.html' with items=figures only %}
</section>
{% endblock %}
{% block how %}
<details class="ui-how__item"><summary>Como calculamos</summary><p>Fórmula em linguagem simples.</p></details>
{% endblock %}
```

Página interna (fornecedor, viagem, remuneração): sobrescreva o bloco `hero` e mantenha o nome da pessoa ou da empresa como título, com o contexto em `eyebrow`.

## Catálogo de componentes

Todos em `templates/components/ui/`, sempre com `only` (regra UI-3). Todo texto é escapado pelo Django; não passe HTML com `safe`.

### Estrutura da página

| Componente | Situação | Use para | Não use para | Parâmetros e vazio |
| --- | --- | --- | --- | --- |
| `page-hero.html` | existe | O cabeçalho e o único `h1` | Título de seção | `module`, `title`, `eyebrow`, `questions` (atalhos por pergunta, só no Início), `period`, `updated_at`, `status`, `detail` (identificação de página interna, como o CNPJ), `back_url`, `back_label`. Sem `title`, usa o do módulo. |
| `metadata.html` | existe | Período, atualização e situação, dentro do hero | Aviso de falha ou de limite | `period`, `updated_at`, `status`, `detail`. Cada parte some se vazia. |
| `read.html` | existe | A frase que muda como a página é lida | Explicação longa, erro | `text`, `href` (opcional; link “Como ler”). |
| `page-nav.html` | existe | Índice das seções (via `module.html`) | Filtros ou abas | `items`: pares (rótulo, âncora). |
| `how.html` | existe | Itens fixos de “Como ler” (via `module.html`) | Aviso que precisa ficar visível | `source_name`, `updated_at`, `verified_at`. Item sem valor não aparece. |
| `terms.html` | existe | Links dos termos usados na página | Explicar o termo ali mesmo | `terms` (objetos de `portal/glossary.py`). |
| `section-heading.html` | existe | Título `h2` de seção | Título da página | `title`, `heading_id`, `eyebrow`, `description`, `aside`. |
| `alert.html` | existe | Aviso que muda o que os números significam (atualização que falhou, valor fora do detalhe) | Explicação | `text`, `tone` (`neutral` quando não é problema), `href` e `label` para o link, `id` e `role` (`alert` para erro no que a pessoa enviou). |
| `empty-state.html` | existe | Sem dados ou filtro inválido | Aviso com dados na tela | `title`, `description`, `action_url`, `action_label`, `heading_level`. |

### Dados

| Componente | Situação | Use para | Não use para | Parâmetros e vazio |
| --- | --- | --- | --- | --- |
| `figures.html` | existe | Os números-chave; o primeiro é o principal | Listas | `items`: `label`, `term` (opcional; o rótulo vira link para `/entenda/`), `value`, `note`, `kind` (`money`, `compact`, `brl`, `count` ou texto). `None` vira “Não informado”; zero continua zero. Sem itens, não passe o componente. |
| `amount.html` | existe | Um valor grande, curto e exato | Valores em linha de lista | `value`. |
| `row.html` | existe | Uma linha de lista ou ranking, dentro de `<ul class="ui-rows"><li>` | Tabela de vários valores | `href` (a linha inteira vira link), `position`, `title`, `short_title` (nome curto acima de 1020 px; a lista leva `ui-rows--stacked` em colunas estreitas), `subtitle`, `value`, `note`, `width`, `tone`, `key` (marca colorida igual à parte da barra; a lista leva `ui-rows--keyed`). Formate no `include`: `value=item.total\|brl_compact`. |
| `rank.html` | existe | A posição (via `row.html`) | Contagem | `position`. |
| `bar.html` | existe | Uma barra proporcional ao maior da lista | Informação sem número ao lado | `width` (0 a 100; zero desenha a barra vazia), `tone` (`blue`, `muted`). Sem número, não use a barra. |
| `stack.html` | existe | Partes de um total, **sempre** com a lista ao lado | Somas com valor negativo | `parts` (`width`; com `name` e `detail`, o componente escreve a legenda nas mesmas cores), `label` (texto para leitor de tela). |
| `trail.html` | existe | A trilha do recorte (todos, área, órgão) | Índice da página | `steps`: `label`, `url`, `current`. |
| `pager.html` | existe | Paginação de listas e seletor de mês | Anos (use o filtro) | Lista: `page`, `previous_url`, `next_url`; some com uma página só. Mês: `label` (o mês mostrado), `previous_url`, `next_url`, `previous_label` e `next_label` (lidos pelo leitor de tela); sem endereço, a seta não aparece. |

### Ações, filtros e termos

| Componente | Situação | Use para | Não use para | Parâmetros e vazio |
| --- | --- | --- | --- | --- |
| `link-button.html` | existe | Ação que leva a outro endereço | Enviar formulário | `href`, `label`, `variant` (`ghost`, `dark`), `external`, `arrow`. |
| `scope.html` | existe | A barra de recorte: um formulário GET com um botão. Use pela tag `{% scope %}` | Vários formulários na mesma tela | `chips` (`label`, `url` para remover), `clear_url`, `action`, `expanded`, `submit`. Os campos vão entre `{% scope %}` e `{% endscope %}`, com `ui-field`. |
| `{% term 'slug' 'texto' %}` | existe | Palavra técnica dentro de uma frase | Dentro de um link ou botão | `slug` de `portal/glossary.py`; o texto é opcional. |
| `glossary.html` | existe | A lista de termos em `/entenda/` | Dentro de páginas de tema | `terms`: `slug`, `plain`, `term`, `explanation`, `module_url`, `module_label`. Cada item tem `id` igual ao `slug`. |

### Exemplos

```django
{% include 'components/ui/figures.html' with items=figures only %}
<ul class="ui-rows">
    <li>{% include 'components/ui/row.html' with href=item.url title=item.title subtitle=item.subtitle value=item.total|brl_compact width=item.width only %}</li>
</ul>
{% include 'components/ui/bar.html' with width=item.width tone='muted' only %}
{% include 'components/ui/stack.html' with parts=parts label='Do combinado ao pago' only %}
{% include 'components/ui/trail.html' with steps=trail only %}
{% include 'components/ui/pager.html' with page=page previous_url=previous_url next_url=next_url only %}
{% include 'components/ui/alert.html' with text=warning only %}
{% include 'components/ui/empty-state.html' with title='Sem registros neste recorte' description=empty_message only %}
{% scope chips=chips %}
    <div class="ui-field"><label for="year">Ano</label><select name="ano" id="year">…</select></div>
{% endscope %}
<p>A despesa passa pelo {% term 'empenho' 'empenho' %} antes do pagamento.</p>
```

`section-heading.html`, `read.html`, `how.html`, `terms.html` e `page-nav.html` aparecem no exemplo da anatomia ou vêm do próprio `module.html`. Quando a lista está vazia, quem decide o que mostrar é a página: `empty-state.html`, nunca um componente de dados sem linhas.

`scope.html` abre sozinho acima de 1020 px onde o navegador tem `::details-content`; nos demais, a pessoa toca em “Filtrar”.

### Classes de apoio

`ui-container`, `ui-section`, `ui-card`, `ui-panel`, `ui-cta`, `ui-eyebrow`, `ui-badge` (`--neutral`; `--warning` só para situação), `ui-note`, `ui-notice`, `ui-columns` (duas seções lado a lado no desktop), `ui-more` (`<details>` para “Como calculamos” e “Ver os demais”), `module-bar`, `ui-actions`, `ui-link`, `ui-back`, `ui-field` (`--wide`), `ui-filters`, `ui-search`, `ui-checkbox`, `ui-how__item` (`<details>` dentro de “Como ler”). Elas são estilizadas só em `static/css/components/` (regra UI-4): o CSS de um tema cuida do seu layout e do seu visual de dados, com classes próprias.

Ícones: `{% load portal %}{% icon 'arrecadacao' %}`. São decorativos (`aria-hidden`); o texto ao lado carrega o significado. Para criar um ícone, adicione um `<symbol>` em grade 24×24, só com traço, em `static/img/icons.svg`.

## Tokens

Tudo em `static/css/tokens.css`; cor escrita fora dele é recusada (ESTILO-1).

| Grupo | Tokens |
| --- | --- |
| Cores | `--color-brand` (`-strong`, `-light`, `-soft`), `--color-ink` (`-soft`), `--color-muted`, `--color-subtle`, `--color-sky`, `--color-surface`, `--color-mist` (`-soft`), `--color-border` (`-strong`), `--color-warning` (`-soft`, `-border`), `--color-focus` |
| Espaços | `--space-1` a `--space-8` (4, 8, 12, 16, 24, 32, 48, 72 px) |
| Raios | `--radius-sm`, `-md`, `-lg`, `-xl`, `-full` |
| Sombras | `--shadow-sm`, `--shadow-card`, `--shadow-float` |
| Layout | `--content-width` (1200 px), `--page-gutter` (32 px; 16 no celular), `--aside-width` |
| Barras fixas | `--header-height` (64 px; 60 no celular), `--subnav-height` (60 px). Use-os em `top` e `scroll-margin-top`. |

**Larguras de quebra:** só 480, 760 e 1020 px (UI-7). Acima de 1020 px há coluna lateral; abaixo, uma coluna, com o índice fixo sob o header. No máximo uma barra fixa além do header.

## Textos padrão

| Situação | Texto |
| --- | --- |
| Número calculado pelo portal | “Cálculo do portal” |
| Campo sem valor | “Não informado” |
| Cargo sem texto útil | “Cargo não informado” |
| Pago maior que o contratado | “acima do registrado” |
| Abrir a lista completa | “Ver os N registros” |
| Mês ainda em curso | “parcial” junto do mês |
| Aviso da fonte | Só no botão do header e no aviso de entrada; o rodapé mantém o link próprio |

Mensagens de erro e de falta de dados vêm de `portal/errors.py`.

## Estados

| Estado | Como aparece | Código |
| --- | --- | --- |
| Sem dados importados | `empty-state.html`; sem números, índice ou “Ver registros” | `DADOS-001` |
| Mês sem registros | Aviso no lugar da lista | `DADOS-002` |
| Atualização falhou | Aviso visível no topo, com a data dos dados mostrados | `DADOS-003` |
| Comparação indisponível | `empty-state.html` | `DADOS-004` |
| Filtro inválido | `empty-state.html` com link para voltar; nunca erro 500 | `PAGAMENTOS-FILTRO`, `COMPARACAO-FILTRO` |
| Mês em curso | “parcial” no período e no gráfico | — |

Falha, filtro inválido e vazio ficam sempre visíveis, nunca dentro de um `<details>`.

## Revisão de tela

A máquina não confere isto; olhe antes de entregar:

- A primeira coisa na tela responde a pergunta do título.
- Cada seção tem um título em forma de pergunta ou de resposta, sem jargão.
- A ordem de foco segue a ordem de leitura, e nenhum foco fica atrás das barras fixas.
- Teclado abre e fecha tudo que o toque abre.
- 320, 390 e 1440 px, sem rolagem horizontal, incluindo os estados vazios e de erro.
- Sem JavaScript, filtros, abas, “Como ler” e o link da fonte continuam funcionando.

O que a máquina confere está em [Engenharia e operação](engenharia-e-operacao.md#travas-automáticas): UI-1 a UI-7, além de `ESTILO-1` e `HTML-1`.

## Onde alterar cada parte

| Responsabilidade | Arquivo |
| --- | --- |
| Catálogo de módulos (nome cidadão, nome oficial, ícone, status) | `portal/modules.py` |
| Termos técnicos, seus grupos e o caminho do dinheiro | `portal/glossary.py` |
| Moeda (`brl`, `brl_compact`), meses, data local | `portal/formatting.py` |
| Tags e filtros (`icon`, `term`, `scope`, `brl`) | `portal/templatetags/portal.py` |
| Variáveis disponíveis em todas as páginas | `portal/context_processors.py` |
| Cores, espaços, raios, sombras, fonte | `static/css/tokens.css` |
| Base tipográfica, foco, `[hidden]` | `static/css/global.css` |
| Container, botões, cards, selos, filtros, rankings, glossário, CTA | `static/css/components/ui.css` |
| Esqueleto, índice, faixa, recorte, números, “Como ler”, termos | `static/css/components/module.css` |
| Barras, linhas, trilha, paginação | `static/css/components/data.css` |
| Hero das páginas | `static/css/components/page.css` |
| Header, rodapé, aviso da fonte | `static/css/components/header/`, `footer/`, `source-dialog.css` |
| Ícones (sprite SVG) | `static/img/icons.svg` |
| Comportamentos (aviso, menu, termo aberto pelo link, busca em listas) | `static/js/portal.js` |

Um tema novo entra em `AVAILABLE` (ou sai de `UPCOMING`) em `portal/modules.py`, com `url_name` e `group`; header, rodapé e Início passam a listá-lo.

## Diárias

Componentes próprios do módulo (`diarias/static/diarias/index.css`): `daily-ticket` (bilhete de uma viagem), `daily-example`, `daily-map` e `daily-panel`. O mapa é SVG com links reais; `index.js` troca só o painel e as abas, sem recarregar. Os 15 municípios têm nomes visíveis no mapa, inclusive em tela estreita; os rótulos ficam acima das áreas e não capturam o clique. Malha em `diarias/map_data.py`, gerada do IBGE. As abas são links com `?ver=` (`motivos`, `orgaos`, `pessoas`, `valores`); lugar, região e busca se preservam entre elas.

## Salários

O mês é o recorte principal: o `pager.html` aparece no topo e no fim da lista, e as setas vão ao mês publicado mais próximo, dizendo os que faltam e mantendo órgão e vínculos. Órgão, vínculos e outro mês ficam em “Filtrar” (`{% scope %}`). A linha mostra posição, nome, órgão, equivalência em salários mínimos, número de vínculos quando há mais de um e o valor abreviado; o valor exato fica na ficha, que envia `X-Robots-Tag: noindex`. Cargo que é só um CPF mascarado aparece como “Cargo não informado” (`portal.formatting.role_label`).

## Arrecadação

Uma barra em partes e uma lista só: cada órgão ou fundo aparece uma vez, com a mesma cor da sua parte, “R$ X,XX de cada R$ 100” e o valor abreviado. A faixa de leitura diz primeiro que são os que mais receberam, não o total do estado. “De onde vem?” só aparece para Tesouro e DETRAN; os valores completos ficam em “Como ler”. Com algum valor negativo, não há barra nem “de cada R$ 100”.

## Início

O `h1` é a pergunta, seguida de um atalho por pergunta de tema. Abaixo, uma “porta” por grupo de `GROUPS` (“O dinheiro entra”, “O dinheiro sai”, “Quem recebe” e “Quem administra”), com uma linha por tema, o número e o período, e “Em breve” no pé. O agrupamento é editorial do portal e não vem da API. Os números saem de `portal/views.py`, que lê só o resumo de cada conjunto. Estilo em `static/css/pages/home/home.css`.

## Órgãos e Entenda

Em Órgãos, o índice da página é o resumo por tipo, com a contagem de cada um; depois vêm a busca e a lista. A busca filtra sem recarregar: input com `data-filter-input="#lista"` e `data-filter-count="#contador"`; itens com `data-filter-item` e `data-filter-text`; grupos com `data-filter-group`. Em Entenda, os termos são agrupados por `GLOSSARY_GROUPS` (`portal/glossary.py`), cada um com endereço próprio (`/entenda/#empenho` abre e destaca o termo) e, quando é usado em um tema, o link “Ver em …”.

## Navegação do header

O header mostra “Início”, “Temas” e “Entenda os termos”. “Temas” é um `<details>` que lista os módulos de `AVAILABLE` por grupo, com ícone, `nav_label` e `question`; publicar um módulo novo não muda a largura da barra. Em uma página de módulo, o botão mostra “Temas · nome do módulo”. A lista abre sem JavaScript; `portal.js` só a fecha com Esc, clique fora ou saída do foco. Abaixo de 1020 px a lista abre dentro do menu, em uma coluna.

## Aviso sobre a origem dos dados

`components/source-dialog.html` abre uma vez por visita (via `sessionStorage`) e explica que os registros financeiros vêm da API de consultas do Portal da Transparência do Governo de Roraima, abreviada na interface como “API Transparência RR”, enquanto o portal os organiza e calcula métricas indicadas nas páginas. O botão “Fonte: API Transparência RR” do header reabre o aviso, em todas as páginas; Ctrl, Cmd ou Shift com o clique abrem a documentação da API. Sem JavaScript, o aviso não abre e o botão é o link para a API.

## Acessibilidade e responsividade

- Alvos interativos com pelo menos 44 px, foco visível e títulos em sequência.
- Valores monetários com `tabular-nums`; valores grandes aparecem por extenso e também exatos.
- `prefers-reduced-motion` desliga as animações; `forced-colors` tem contornos de reserva.
- Ao mudar uma classe compartilhada, confira as páginas em 320, 390 e 1440 px, incluindo os estados vazios.
