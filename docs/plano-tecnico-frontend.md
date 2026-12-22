# Plano técnico: novo frontend do portal

> **Status em 21/12/2026: aprovado, em implementação.** Junta as decisões do artefato “Alternativas de frontend” (v2), feitas antes da mudança do backend, com o que a branch `feature/62-alterar-arquitetura-da-aplicação` mudou. A implementação está na branch `feature/63-refazendo-componentes-design-system`; a seção 8 diz o que já foi entregue.

**Alcance:** templates, CSS, JavaScript, o contexto que as views entregam, o [Design system](design-system.md) e as travas que o fazem valer. No backend, a fase 0b e um cabeçalho de resposta (A10). Não muda coleta, regra de áreas, fórmula nem a API de leitura.

## 1. Decisões

### Tomadas por você nesta rodada

| # | Tema | Decisão |
| --- | --- | --- |
| 1 | Lista de registros | Todo recorte abre com o resumo e um link “Ver os N registros” (`?ver=registros`). Escolher despesa ou recebedor continua indo direto aos registros. Links antigos continuam válidos. |
| 2 | Trilha e áreas | Etapa com uma única opção é pulada. Ano sem regra de áreas mostra “Por órgão” na raiz: 6 maiores e os demais. |
| 3 | Comparação entre anos | `/pagamentos/comparar/` ganha o novo esqueleto e linhas compactas. A raiz de Pagamentos mostra uma linha com link. |
| 4 | Páginas internas | Recebem o esqueleto novo; o conteúdo central não muda. `/contratos/vencendo/` ganha paginação. |
| 5 | Início, “O dinheiro entra” | Mantém o maior órgão com nome e período, não a soma dos cinco. |
| 6 | Contrato pago acima do contratado | Barra cheia e texto neutro “acima do registrado”, sem selo laranja. |
| 7 | Backend | CPF mascarado (**feito**, como `***.456.789-**`) e consultas de Pagamentos em `pagamentos/selectors.py` (fase 0b). |
| 8 | Aviso da fonte | O botão do header abre o aviso. Sem JavaScript, continua sendo o link para a API. |

### Assumidas por mim e aprovadas com o plano

| # | Tema | O que assumi | Por quê |
| --- | --- | --- | --- |
| A1 | Percentuais “de cada R$ 100” | Duas casas decimais | Com inteiros, a Arrecadação soma R$ 101. |
| A2 | Setas de mês em Salários | Vão ao mês disponível mais próximo e avisam o que falta | Setembro de 2026 não existe no banco. |
| A3 | Data de conferência (`verified_at`) | Fica em “Como ler esta página” | É detalhe. Falha de atualização, filtro inválido e vazio ficam sempre visíveis. |
| A4 | Diárias no Início | Ganha número em destaque | O artefato supunha que ele já existia; a view não o envia. |
| A5 | “De onde vem?” em Arrecadação | Só para Tesouro e DETRAN | Nos demais, o texto é genérico e vai para “Como ler”. |
| A6 | CPF em cargo e em nome de fiscal | **Feito** junto com a fase 0a. | |
| A7 | Título das páginas internas | Mantém o nome da pessoa ou do fornecedor | Ali a pergunta não ajuda; o contexto vai acima do título. |
| A8 | Destino sem identificação em Diárias | Aparece com a sua parte (0,7% das viagens) | Sem ele, as partes não somam 100%. |
| A9 | Cargo que é só um CPF mascarado | A tela mostra “Cargo não informado” | `***.456.789-**` no lugar de um cargo não diz nada. São 2 registros de diárias. |
| A10 | `noindex` na ficha de remuneração (S7) | Entra na fase 6 | É um cabeçalho em uma view que a fase já altera. |
| A11 | Larguras de quebra | Só 480, 760 e 1020 px | Hoje há 13 valores diferentes. |
| A12 | Dívida das regras novas | Entra em `EXCEPTIONS`, com teto que só diminui | O [AGENTS.md](../AGENTS.md) proíbe aumentar a lista sem perguntar. **Aprovado com o plano.** |

## 2. O que muda no artefato

| Artefato dizia | Situação atual | Ajuste |
| --- | --- | --- |
| Um conjunto anual de Pagamentos | Meses publicados um a um, com 2025 e 2026 | Período e avisos vêm de `PaymentMonth`; mês em curso é marcado como parcial. |
| Não havia comparação entre anos | Existe `/pagamentos/comparar/` | Entra no esqueleto novo (decisão 3). |
| Raiz sempre com três áreas | A regra vale só para 2026 | Raiz por órgão nos outros anos. **Afeta 2027 assim que janeiro for publicado.** |
| Área, depois órgão, depois tipo | Saúde tem 1 de 2 unidades com registros | Pula a etapa e nomeia o órgão (decisão 2). |
| Lista de registros sempre na página | 92.281 registros em 2026; `?area=todos` leva 389 ms já aquecida | Resumo com cache e lista sob demanda (decisão 1). |
| Arrecadação em partes inteiras | 65,1 + 21,7 + 7,1 + 3,5 + 2,7 arredonda para 101 | Duas casas (A1). |
| Lista como “órgãos” em Arrecadação | “Operações Especiais” não é um órgão | Usar “órgãos e fundos” e explicar em “Como ler”. |
| Barra combinado, conferido e pago | Pago supera o contratado em 172 fornecedores, 17 deles entre os 50 maiores | Barra limitada a 100% com texto (decisão 6). |
| Salário mínimo no detalhe | Só há valor de referência para 2026 | Mantém o estado “sem referência para este ano”. |
| Nomes curtos nas trilhas | Há nomes com cerca de 100 caracteres | Quebra em duas linhas; o nome completo nunca é cortado sem alternativa. |
| Termos sem agrupamento | 22 termos, 3 sem lugar no caminho do dinheiro | Um quinto grupo: “Sobre a fonte e os dados”. |

## 3. Componentes

Todos os templates ficam em `templates/components/ui/`, com CSS em `static/css/components/`.

### Reutilizar sem mudar

`amount.html`, `empty-state.html`, `link-button.html`, `rank.html`, `section-heading.html`, a tag `icon`, os filtros `brl` e `brl_compact`, `portal/errors.py`, a busca `data-filter-input`, o mapa e o bilhete de Diárias.

### Alterar

| Componente | Mudança | Efeito |
| --- | --- | --- |
| `page-hero.html` | `h1` = pergunta; acima, ícone e nome do módulo | 14 páginas |
| `metadata.html` | Sai o selo da fonte; ficam período, atualização e situação | Só o hero |
| `header.html` | Link da fonte ganha `data-source-open`; `portal.js` intercepta o clique | Todas |
| `source-dialog.html` | Sem mudança de texto; passa a ser aberto pelo header | Todas |
| `glossary.html` | `id` por termo, grupo e link “Ver em <tema>” | `/entenda/` |
| `ui-badge--warning` | Restrito a situação que pede atenção | Sai de 42 linhas de Salários e 7 de Contratos |
| `ui-rank-card` | Vira linha: posição, nome, complemento, número e barra | Contratos, Diárias, Arrecadação, Salários |
| `portal/glossary.py` | `Term` ganha `slug`, `group` e `module` | Sem mudar os textos |
| `portal/modules.py` | Temas em preparação ganham `nav_label` curto | Linha “Em breve” |
| `portal/views.py` | Destaque de Diárias, lendo só o resumo do ano | Início |

### Criar

| Componente | Parâmetros | Usado em |
| --- | --- | --- |
| `templates/module.html` (base) | Blocos `hero`, `read`, `nav`, `content`, `how`, `terms` | Todos os módulos e páginas internas |
| `read.html` | `text`, `href` | Faixa de leitura: uma frase e o link “Como ler” |
| `how.html` | `source_name`, `updated_at`, `verified_at`; o corpo vem do bloco da página | “Como ler esta página” |
| `terms.html` | `terms` | Links curtos para `/entenda/#termo` |
| `{% term %}` (tag) | `slug`, `label` | Termo sublinhado dentro do texto |
| `page-nav.html` | `items` (rótulo, âncora) | Índice fixo |
| `scope.html` | `chips`, `clear_url`, `open` | Barra de recorte: um formulário GET, um botão |
| `figures.html` | `items` (rótulo, valor, nota) | Números-chave |
| `bar.html` | `width`, `tone` | Barra simples; única com largura calculada |
| `stack.html` | `parts`, `label` | Barra em partes, sempre com lista ao lado |
| `row.html` | `href`, `position`, `title`, `subtitle`, `value`, `note`, `width` | Listas de todos os módulos |
| `trail.html` | `steps` | Trilha de Pagamentos |
| `pager.html` | `page`, `previous_url`, `next_url` | Registros, viagens, pessoas, vencendo |
| `pagamentos/selectors.py` | — | Consultas hoje em `pagamentos/views.py` |

### Remover

| O quê | Substituído por | Fase |
| --- | --- | --- |
| `glossary-section.html` (13 páginas) | `terms.html` | Sai quando a última página migrar |
| `module-card.html` e os cartões de temas futuros | Linhas do Início | 5 |
| Painel do hero, seções por grupo e glossário do Início | Quatro portas | 5 |
| `ui-seal` e as notas “Fonte:” de Pagamentos e Diárias | Botão do header | 1, 2 e 4 |
| `payment-panel`, `payment-spark`, `_split.html` | Linhas, gráfico por mês e `stack.html` | 2 |
| `payment-compare` em cartões | `row.html` | 2 |
| Sete estilos de barra: `payment-branch__track`, `share-list__track`, `history-chart__track`, `daily-row__track`, `daily-places__track`, `revenue-chart__track`, `contract-card__progress` | `bar.html` | Cada um na fase do seu módulo |
| Exceções `CAMADA-2` de `api/views.py` e `pagamentos/comparison.py` | — | 0b |

Remover só depois de uma busca confirmar que não sobrou uso. Cada cor retirada de um CSS reduz o teto de `ESTILO-1` desse arquivo.

## 4. Design system e harness

O objetivo é que uma tela nova siga o mesmo padrão sem depender de alguém lembrar. O documento diz o padrão, o `AGENTS.md` manda lê-lo e as travas recusam o que uma máquina consegue conferir.

### O que o design-system.md passa a conter

| Parte | Conteúdo |
| --- | --- |
| Princípios | Pergunta antes do termo técnico; resumo antes do detalhe; primeiro em 320 px; funciona sem JavaScript; cálculo do portal identificado; ausência não é zero; cor nunca é o único sinal; sem acusação (selo de alerta só para situação); alvo de 44 px; dinheiro com período e unidade |
| Anatomia da página | Ordem dos blocos de `module.html` e o que vai em cada um |
| Catálogo de componentes | Por componente: quando usar, quando não usar, parâmetros, exemplo, estado vazio |
| Tokens | Cores, espaçamentos, raios, larguras de quebra e altura das barras fixas |
| Textos padrão | “Cálculo do portal”, “não informado”, “acima do registrado”, “Ver os N registros” |
| Estados | Sem dados, filtro inválido, falha de atualização, mês parcial, com o código de `portal/errors.py` |
| Revisão de tela | Lista curta do que a máquina não confere: clareza, ordem de leitura, teclado, 320, 390 e 1440 px |

Os princípios vêm de [Produto e linguagem](produto-e-linguagem.md), [Dados e privacidade](dados-e-privacidade.md) e das decisões deste plano. O documento marca cada componente como **existe** ou **pendente**, e cada fase atualiza o seu. Hoje ele ainda descreve o selo da fonte, o `module-card` e a Home por grupos, que saem.

### Regras novas em `tools/check_rules.py`

Cada uma ganha exemplos certos e errados em `portal/test_architecture.py`. O hook e o CI passam a recusar.

| Regra | Recusa | Ocorrências hoje |
| --- | --- | --- |
| UI-1 | Componente em `templates/components/ui/` sem entrada no design-system.md | 0 |
| UI-2 | `style="` fora de `bar.html` e `stack.html` | 18, em 9 arquivos |
| UI-3 | `include` de `components/ui/` sem `only` | 0 |
| UI-4 | Seletor `.ui-*` em CSS fora de `static/css/components/` | 32, em 8 arquivos; inclui ajustes legítimos de contexto |
| UI-5 | `<h1>` fora de `page-hero.html` | 2: Início e página de erro |
| UI-6 | `<script>` escrito no template, fora de `default.html` | 0 |
| UI-7 | `@media` com largura diferente de 480, 760 ou 1020 px | 11 |

`ESTILO-1` (cor só nos tokens) e `HTML-1` (escape) continuam como estão. UI-1 compara arquivos entre si, então roda na suíte e no CI, como `ENV-1`.

As contagens são de uma busca por texto feita agora. Os números finais saem das regras já escritas, na fase 1. A página de erro fica como exceção permanente.

### Instruções ao assistente

| Arquivo | Mudança |
| --- | --- |
| `.claude/settings.json` | Recriar e versionar: `PostToolUse`, `Edit\|Write`, chamando `tools/claude_hook.py` |
| `AGENTS.md` | Em “Antes de escrever”: usar o componente do catálogo; se faltar, criar em `templates/components/ui/` e registrar no mesmo trabalho |
| `AGENTS.md` | Em “Pronto quando”: tela conferida em 320, 390 e 1440 px |
| [Engenharia e operação](engenharia-e-operacao.md#travas-automáticas) | Listar as regras novas e o que elas não pegam |

**Limite:** o hook só vê edições feitas com Edit e Write. Edição pelo terminal ou por outro editor depende da suíte e do CI.

## 5. Telas e endereços

Nenhum endereço atual deixa de funcionar.

| Tela | Endereço | Primeiro o que a pessoa vê | Depois |
| --- | --- | --- | --- |
| Início | `/` | Pergunta e 6 atalhos | Quatro portas com número e período; “Em breve”; ouvidoria |
| Pagamentos | `/pagamentos/` | Total do período | Por área ou por órgão; mês a mês; quem mais recebeu; maiores pagamentos; linha da comparação |
| Pagamentos, registros | `?ver=registros`, `?despesa=`, `?credor=` | Mesma trilha e total | Lista paginada, ordem por valor ou data |
| Comparação | `/pagamentos/comparar/` | Diferença total | Linhas por folha, tipo, mês e órgão; meses excluídos e aviso de inflação visíveis |
| Contratos | `/contratos/` | Combinado, conferido e pago | Fornecedores; por órgão; vencem em 90 dias; ano a ano |
| Fornecedor | `/contratos/fornecedor/<id>/` | Três números | De quais órgãos depende; contratos; link da Receita |
| Vencendo | `/contratos/vencendo/?orgao=&pagina=` | Quantidade e prazo | 20 por página, como em Diárias |
| Diárias | `/diarias/?ver=motivos\|orgaos\|pessoas\|valores` | Números e aviso de valores em lote | Mapa com painel; regiões; abas |
| Salários | `/remuneracoes/` | Mês com setas | Filtro; linhas clicáveis inteiras |
| Arrecadação | `/receita-arrecadada/` | Limite da lista | Barra em partes e uma linha por órgão ou fundo |
| Órgãos | `/unidades/` | Resumo por tipo | Busca e lista atuais |
| Entenda | `/entenda/#termo` | Grupos | 22 termos, com o escolhido em destaque |

### Regras dos parâmetros

- **`ver` em Pagamentos** aceita só `registros`. Outro valor responde 400 com `PAGAMENTOS-FILTRO`, como os demais filtros do módulo.
- **Links antigos:** `pagina` ou `ordem` sem `ver` abrem os registros. O trecho `#registros` não chega ao servidor, então o link “Ver os N registros” recebe esse `id`.
- **`?area=todos`** mostra o mesmo resumo da raiz. O endereço continua aceito.
- **`orgao` sem `area`:** a trilha descobre a área pela regra do ano.
- **`ver` em Diárias** aceita as quatro abas; outro valor mostra a primeira, com aviso, e responde 200 como hoje. Links de lugar, região, busca e aba preservam o parâmetro.
- **`pagina` inválida ou acima do limite** cai na página válida mais próxima.

### Contexto que as views passam a entregar

Toda página envia `read` (frase), `nav` (âncoras das seções que existem), `glossary` e `how`. Em Pagamentos somam-se:

| Chave | Conteúdo |
| --- | --- |
| `trail` | Etapas com rótulo, endereço e indicação da atual |
| `breakdown` | Título da divisão (`Por área`, `Por órgão`, `Por tipo de despesa`) e linhas |
| `single_unit` | Nome do órgão quando a etapa foi pulada |
| `records_url`, `record_count` | Link e quantidade para “Ver os N registros” |

A chave de cache ganha uma versão de formato (`pagamentos:v2:…`). Sem isso, um resumo guardado antes da atualização poderia chegar com o formato antigo ao template novo, por até uma hora.

## 6. Casos de uso e aceitação

| # | Situação | Resultado esperado |
| --- | --- | --- |
| U1 | Abrir Pagamentos de 2026 | Total, período e quatro linhas: três áreas e “Demais órgãos”. Nenhuma lista de registros. |
| U2 | Escolher Saúde | Mostra direto “Por tipo de despesa”, com o nome do único órgão com registros. |
| U3 | Escolher Educação e um órgão | A trilha mostra os três níveis; cada um volta ao anterior mantendo ano e mês. |
| U4 | Abrir Pagamentos de 2025 | “Por órgão”: 6 maiores; os demais em uma lista que se expande. |
| U5 | “Ver os N registros” | Lista paginada com a mesma trilha; N igual ao total da lista. |
| U6 | Abrir `?area=saude&pagina=3` salvo antes | Página 3 dos registros. |
| U7 | `?ver=abc`, `?credor=%00`, mês 13 | 400 com mensagem do catálogo, nunca 500. |
| U8 | Última coleta falhou | Aviso visível no topo, com a data dos dados mostrados. |
| U9 | Mês em curso | Marcado como parcial no período e no gráfico. |
| U10 | Comparar com um só ano encerrado | Mensagem `DADOS-004`; a raiz não mostra o link. |
| U11 | Fornecedor com CPF no nome (já coberto pela fase 0a) | As telas novas mostram `***.456.789-**` como recebem, sem recortar nem remontar o documento. |
| U12 | Pago acima do contratado | Barra cheia, valor pago escrito e “acima do registrado”. |
| U13 | Contratos vencendo, página 2 de um órgão | 20 linhas, filtro mantido e contagem total correta. |
| U14 | Salários de agosto de 2026 | A seta seguinte vai a outubro e a página diz que setembro não está disponível. |
| U15 | Escolher um lugar no mapa com a aba Pessoas aberta | O painel troca e a aba continua a mesma, com e sem JavaScript. |
| U16 | Diária com valor em lote | Aviso neutro visível, sem recolher. |
| U17 | Abrir `/entenda/#empenho` | O termo aparece abaixo das barras fixas e destacado. |
| U18 | Módulo sem dados importados | `DADOS-001`; números, índice e “Ver registros” não aparecem. |
| U19 | Valor zero e valor ausente | “R$ 0,00” e “não informado” são textos diferentes. |
| U20 | Sem JavaScript, em 320 px | Trilha, filtros, abas, “Como ler” e fonte funcionam; não há rolagem horizontal. |
| U21 | Só com teclado | Ordem de foco segue a leitura; nenhum foco fica atrás das barras fixas. |
| U22 | Documento de pessoa física ainda no formato antigo (`***.***.***-12`) | A tela mostra o valor gravado; nenhum template depende do formato. |
| U23 | Viagem cujo cargo é só um CPF mascarado | “Cargo não informado” (A9). |
| U24 | Abrir a ficha de uma remuneração | A resposta leva `X-Robots-Tag: noindex` (A10). |

U1 a U19 e U22 a U24 viram testes Django, exceto a posição na tela em U17. U15 com JavaScript, U17, U20 e U21 são conferidos no navegador em 320, 390 e 1440 px.

## 7. Alternativas técnicas

| Questão | Escolha | Alternativas e motivo |
| --- | --- | --- |
| Como o padrão é cobrado | **Documento e regras em `check_rules.py`** | Só documento depende de ser lido. Uma skill do Claude Code repetiria as docs e só valeria para ele. Stylelint e djlint trariam dependências novas, e o stylelint exige Node. |
| Esqueleto comum | **Herança:** `module.html` com blocos | `include` não recebe corpo de HTML; `simple_block_tag` resolveria, mas espalha a estrutura por tags Python. |
| Índice e “Como ler” em dois lugares | **Um só elemento**, posicionado por CSS grid | Duplicar no HTML repete conteúdo para leitor de tela. Na lateral, “Como ler” vem antes e o índice fixo depois, para ter espaço para acompanhar a rolagem. |
| Filtro fechado no celular e aberto no desktop | **CSS com `::details-content`**, sob `@supports` | Abrir por JavaScript causa salto na tela. Onde o navegador não oferece o recurso, a pessoa toca para abrir. Precisa ser provado na fase 1; o plano B é o JavaScript. |
| Largura das barras | **`style` só em `bar.html` e `stack.html`** | SVG com `width` dispensaria `style` e ajudaria uma futura política de segurança de conteúdo (S6). Centralizar agora deixa essa troca em dois arquivos. |
| Resumo da raiz de Pagamentos | **Uma consulta agrupada por órgão**, somada por área em Python | Hoje são quatro montagens completas (estado e três áreas). Uma tabela de totais por mês seria mais rápida, mas muda a coleta. |
| Contagem da lista | **Reaproveitar o total já calculado** no paginador | Evita a contagem repetida (parte do P1). |
| Abas de Diárias | **Links com `?ver=`** | Abas por JavaScript escondem conteúdo de quem não o tem e não geram link para compartilhar. |

## 8. Fases

Cada fase é entregue sem commit, para você revisar, com sugestão de mensagem. Ao fim de cada uma, um agente independente, sem o contexto da implementação, confere requisitos e código.

| Fase | Entrega | Principais arquivos | Testes que mudam |
| --- | --- | --- | --- |
| ~~**0a** CPF~~ | **Concluída.** `mask_cpf` e `mask_cpf_in`, mappers e três migrações (`contratos/0002`, `diarias/0005`, `integrations/0011`) | — | — |
| ~~**0c** Harness~~ | **Concluída.** `.claude/settings.json` recriado; o teste das travas voltou a passar | `.claude/settings.json` | Nenhum |
| ~~**0b**~~ Consultas (concluída) | `pagamentos/selectors.py`, sem mudar resultado; R3 fechado | `pagamentos/views.py`, `comparison.py`, `api/views.py`, `tools/check_rules.py` | Só a importação de `PAYROLL` |
| ~~**1**~~ Base (concluída) | Componentes novos, base, header e aviso; design-system.md reescrito; regras UI-1 a UI-7 com a dívida atual; `AGENTS.md`; as páginas seguem como estão | `templates/`, `ui.css`, `page.css`, `tokens.css`, `portal.js`, `glossary.py`, `tools/check_rules.py`, `docs/` | `portal/tests.py`, `portal/test_architecture.py` |
| ~~**2**~~ Pagamentos (concluída) | Resumo por recorte, registros, comparação | `pagamentos/` | Painéis, divisão, larguras e frases da comparação |
| ~~**3**~~ Contratos (concluída) | Lista, fornecedor, vencendo paginado; P4 fechado; carregar só os campos usados (parte de P3) | `contratos/` | Percentuais, “Nome oficial” e link da Receita na lista |
| ~~**4**~~ Diárias (concluída) | Abas, regiões com parte, painel; mensagens no catálogo (parte de R2); cargo que é só CPF (A9) | `diarias/` | Rótulos e contagem de exemplos |
| ~~**5**~~ Início (concluída) | Perguntas, quatro portas, destaque de Diárias; só o resumo de cada conjunto (P3) | `portal/`, `home.css` | Títulos, grupos e “Em preparação” |
| ~~**6**~~ Salários (concluída) | Setas, filtro, linhas; `noindex` na ficha (S7) | `remuneracoes/` | Valor exato sai da lista e fica no detalhe; novo para o cabeçalho |
| ~~**7**~~ Arrecadação (concluída) | Barra em partes e lista única | `receita_arrecadada/` | Valor exato e título “Os 5 órgãos…” |
| ~~**8**~~ Órgãos e Entenda (concluída) | Resumo por tipo, termos por grupo; remoção final do que ficou sem uso | `unidades/`, `portal/` | “Nome oficial” |

**Ordem:** a 0c é a primeira. A 0b vem antes da 2. A 1 vem antes de todas as telas. De 2 a 7 a ordem pode mudar. A 8 fecha, porque remove o glossário antigo.

**Pronto em cada fase:** as cinco verificações do [AGENTS.md](../AGENTS.md) passam; nenhuma exceção nova; casos válido, inválido e vazio testados; tela conferida em 320, 390 e 1440 px; [Design system](design-system.md) atualizado, tetos das regras UI reduzidos e, quando couber, [Pagamentos](pagamentos.md) e [Mapeamento de fraquezas](mapeamento-de-fraquezas.md) atualizados. A fase 8 termina sem dívida de UI-2 e UI-7; o que sobrar de UI-4 é justificado um a um. Um teste antigo só muda quando a frase que ele confere mudou por decisão deste plano.

### Limites de tamanho e tempo

Medidos no banco local, com o mesmo método, antes e depois.

| Página | Hoje: HTML / tempo já aquecida | Meta |
| --- | --- | --- |
| `/pagamentos/?area=todos` | 148 KB / 389 ms | Até 60 KB / 60 ms |
| `/pagamentos/?area=saude` | 90 KB / 154 ms | Até 60 KB / 60 ms |
| `/contratos/vencendo/` | 250 KB / 116 ms | Até 60 KB / 60 ms |
| `/contratos/` | 163 KB / 98 ms | Não piorar |
| Demais | Medidas de 21/12/2026 | Não piorar mais de 10% |

As metas são estimativas minhas. Se uma não for atingida, eu informo o número medido em vez de cortar conteúdo.

## 9. Riscos

| Tipo | Risco | Resposta |
| --- | --- | --- |
| Privacidade | Um documento de pessoa física no formato antigo mostra os 2 últimos dígitos; o nome do mesmo fornecedor pode mostrar os 6 do meio. Juntos, sobram cerca de 10 CPFs possíveis | Rodar a coleta de contratos logo depois das migrações e antes de publicar. Não conferi se algum registro tem os dois. |
| Privacidade | As linhas de Pagamentos já gravadas não passaram pela nova máscara. A coleta antiga descartava só o CPF sem separador ou com pontos e traço | Consultar o banco antes de publicar; se houver outro formato, uma migração igual às outras. **Não conferi:** o banco local estava desligado. |
| Privacidade | CPF separado por espaços não é reconhecido, e as migrações não podem ser desfeitas | Limite registrado no achado S1; copiar o banco de produção antes de migrar. |
| Dados | Pular a etapa pode parecer que a área tem um só órgão | Texto: “Só este órgão tem registros no período”. |
| Dados | Percentual do portal lido como dado oficial | “Cálculo do portal” na lista e fórmula em “Como ler”. |
| Desempenho | Páginas finais de 92 mil registros continuam lentas (P2) | Fora deste plano; o resumo deixa de depender da lista. |
| Interface | Header, trilha e índice fixos ocupam a tela do celular | No máximo uma barra além do header; altura em token, usada também na rolagem até âncoras. |
| Interface | Páginas antigas e novas convivem entre as fases | A fase 1 não remove nada em uso. |
| Endereços | Fichas de pessoas e fornecedores dependem de `DJANGO_SECRET_KEY`. Trocar a chave muda esses endereços | Manter a mesma chave no web, no scheduler e nas coletas. Com `DEBUG=False`, a chave de exemplo agora é recusada. |

## 10. Achados abertos e o que este plano faz

| Achado | Neste plano |
| --- | --- |
| S5, portas do Compose de desenvolvimento | Fora. Não é frontend, mas é o primeiro da fila no mapeamento. |
| S6, sem política de segurança de conteúdo | Fora. O plano não cria script inline e concentra os `style` em dois componentes. |
| S7, ficha de remuneração indexável | Fase 6 (A10). |
| S10, admin, dependências e retenção | Fora. |
| R1, redação sobre consultar a fonte | Fora. Nenhuma tela nova consulta a fonte. |
| R2, mensagens e código HTTP | Parte: mensagens de Diárias e estado sem dados (fases 4 e U18). O código HTTP não muda. |
| R3, regras de Pagamentos na view | Fase 0b. |
| R4, cores fora dos tokens | Só as dos CSS alterados. O mapa de Diárias fica como está. |
| R5, `paleta-cores.txt` e `.idea/` | Fora. São arquivos seus; posso apagar ou mover se você pedir. |
| P1 | Parte, na fase 2. |
| P3, P4 | Fases 3 e 5. |
| P2, P5, P6 | Fora. |
| D1 a D5, código repetido | Fora. A máscara de CPF já nasceu compartilhada. |

## 11. Antes de publicar o backend

Vale para o que veio da `feature/62`, mesmo que o frontend não seja aprovado.

1. Copiar o banco de produção: as migrações de CPF não têm volta.
2. Contar as linhas de `integrations_daily` e `integrations_credor`, que a migração `integrations/0010` apaga.
3. Aplicar as migrações, incluindo `integrations/0011`, e rodar a coleta de contratos.
4. Conferir CPF em outros formatos nas linhas de Pagamentos.
5. Usar a mesma `DJANGO_SECRET_KEY` em web, scheduler e GitHub Actions.

## 12. Fora deste plano

- Os achados marcados como “Fora” na seção 10.
- Regra de áreas para 2025 ou 2027.
- Mudanças na coleta, na API de leitura e nas cores do mapa de Diárias (R4).
- Atualização do artefato, que continua descrevendo a versão anterior.
