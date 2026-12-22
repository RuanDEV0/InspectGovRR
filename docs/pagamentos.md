# Pagamentos do estado

A consulta pública em `/pagamentos/` abre com o total do período e a divisão por área (saúde, segurança pública e educação). Dali a pessoa desce por órgão, tipo de despesa ou recebedor, até os registros que compõem o valor. A data do pagamento determina o mês da consulta. A coleta mais recente pode incluir um mês em andamento, até a data de atualização mostrada na página.

## Fonte e cálculo

A coleta usa `/api/v1/pagamento/json` e confere o número de linhas com `totalElements` de `/api/v1/pagamento` para o mesmo filtro. A validação de 12/11/2026 trouxe 81.247 registros para janeiro a novembro. As 11 exportações corresponderam às contagens mensais, todas as datas pertenceram ao mês solicitado e a chave unidade + número do pagamento foi única no conjunto. A execução levou cerca de 6 min e 9 s em um banco local isolado. Esse tempo depende do volume e da resposta da API.

O coletor usa `anoInicio`, `anoFinal`, `mesInicio` e `mesFinal`. Na validação, consultas a outro mês e ano retornaram datas de pagamento correspondentes. O endpoint `top-valor-total-pagamento` retornou HTTP 400 para os filtros tentados. A validação dos valores contra um total independente da fonte permanece pendente.

O total mostrado é a soma de `valorPagamento` com o sinal recebido, para o período e os filtros selecionados. A contagem informa o número de registros que entram nessa soma. A amostra trouxe valores zerados e nenhum negativo. A forma como a fonte representa estornos permanece pendente.

## Resumo, trilha e registros

A página tem um formato só. A trilha “Estado inteiro › área › órgão › tipo” diz onde a pessoa está e cada etapa volta à anterior mantendo ano e mês. Todo recorte abre no resumo (total, divisão, meses, recebedores e maiores pagamentos); a lista de registros é pedida por “Ver os N registros” (`?ver=registros`). Escolher um tipo de despesa ou um recebedor vai direto à lista, e endereços antigos com `pagina` ou `ordem` continuam abrindo a lista.

A divisão é o próximo passo da trilha: “Por área” no estado inteiro (três áreas e “Demais órgãos”), “Por órgão” dentro de uma área ou em ano sem regra de áreas (os seis maiores, os demais sob “Ver os demais”) e “Por tipo de despesa” dentro de um órgão. Quando a área tem registros de um órgão só, a etapa é pulada e a página diz qual é o órgão. “Detalhar” reúne as outras listas por órgão e por tipo de despesa.

Ao trocar o ano no formulário, a área é mantida só se o ano novo tiver a regra; órgão, despesa e recebedor recomeçam, porque mudam de um ano para outro. Todos os números abaixo são cálculos do InspectGovRR sobre os registros importados e não existem como campos da API.

| Número | Fórmula |
| --- | --- |
| Total | Soma de `valorPagamento` dos registros do recorte no período. |
| Média por dia | Total dividido pelos dias corridos do período. No mês da última coleta, a contagem vai até a data da atualização. |
| Do total pago pelo estado | Total do recorte dividido pelo total do estado no período, vezes 100. Só aparece dentro de uma área ou órgão. |
| Folha, de cada R$ 100 | Soma dos registros com `descTipoDespesa` igual a “Folha de Pagamento” dividida pelo total do recorte, vezes 100. |
| “De cada R$ 100” nas linhas da divisão | Soma de cada área, órgão ou natureza dividida pelo total do recorte, vezes 100, com duas casas. Sem parte nem barra quando o total não é positivo ou alguma linha soma valor negativo. |
| Valor por mês | Soma por mês da data de pagamento. Aparece quando nenhum mês está selecionado; o mês em andamento é marcado no período e no gráfico. |
| Quem mais recebeu fora da folha | Registros com formato de CNPJ e tipo diferente de “Folha de Pagamento”, somados pelo nome do credor. Como o CNPJ é descartado na coleta, nomes idênticos de credores diferentes seriam somados juntos, e a lista pode incluir órgãos públicos e bancos. O filtro `credor` da página usa o mesmo nome. |
| Parte paga a órgãos do próprio estado | Soma dos registros cuja natureza de despesa tem modalidade de aplicação 91 (3º e 4º dígitos do código), que a classificação orçamentária reserva às operações entre órgãos, fundos e entidades do mesmo orçamento. |
| Maiores pagamentos | Os dez registros de maior `valorPagamento` do recorte. Pessoa física aparece sem nome. |

A lista de registros vem ordenada pelos maiores valores; a ordem por data é opcional. Os resumos ficam em cache por versão dos meses publicados, mês, área e órgão (uma hora, no banco, compartilhado entre os processos web); recoletar qualquer mês do ano muda a versão.

O total é a soma dos registros de pagamento e não o dinheiro que deixou os cofres públicos. Entram nele pagamentos a outros órgãos e fundos do estado, a bancos e à previdência; em registros de folha, o credor informado pode ser o próprio órgão. A página diz isso junto ao número e não desconta nenhuma parcela, porque só a modalidade 91 identifica essas operações de forma determinística. Na coleta de 12/11/2026 a modalidade 91 somou R$ 284,8 milhões em 1.405 registros, de um total de R$ 7,81 bilhões.

Até 12/11/2026 o CPF mascarado não era reconhecido, e os registros de pessoa física apareciam como “Recebedor não identificado”. A correção vale para os conjuntos coletados depois dela. Na recoleta feita em seguida, 19.205 registros (R$ 50,3 milhões) foram classificados como pessoa física e 944 (R$ 346,2 milhões) não traziam CPF nem CNPJ.

Pendências: valor por habitante (depende de registrar a população do IBGE como insumo externo) e identificação do recebedor por CNPJ, que tornaria o agrupamento exato mas depende da revisão de privacidade.

## Comparação entre anos

`/pagamentos/comparar/` compara o ano mais recente do portal com um ano anterior (`?ano=`; por padrão, o imediatamente anterior disponível). Carregue o ano de referência com `python manage.py sync_payments --year 2025`; depois disso, a verificação em rodízio também o cobre.

Só entram os meses **encerrados**: coletados ou conferidos depois do último dia do mês, no horário de Roraima. O intervalo vai de janeiro até o último mês encerrado nos dois anos, e a página explica cada mês que ficou de fora (em andamento, ano de referência mais curto, ano mais novo sem mês encerrado). Como o mês anterior ao atual ainda é recoletado, a página avisa que a diferença no último mês pode mudar. Enquanto o ano novo não tiver um mês encerrado, a comparação continua entre os dois anos anteriores. Todos os números são cálculos do InspectGovRR.

| Número | Fórmula e recorte |
| --- | --- |
| Total, folha, parte paga a órgãos do estado e valor por mês | Mesmas somas da página de Pagamentos, em cada ano. |
| Diferença | `atual − referência`, escrita como “a mais” ou “a menos”. |
| Variação | `(atual − referência) / referência × 100`, com uma casa. Omitida quando o valor de referência é zero ou negativo. |
| Tipo de despesa | Casado por `codNaturezaDespesa`, que aparece junto ao nome porque nomes se repetem entre códigos. Um código sem registros em um dos anos aparece como “Sem registros com este código”, não como zero. |
| Órgãos | Só os códigos presentes nos dois anos, com o nome do ano atual. Os demais são listados à parte e continuam nos totais. |

Os valores não são corrigidos pela inflação, e a página diz isso. Não há comparação por área: a regra de áreas vale só para 2026. Uma diferença pode vir da classificação dos registros, da organização dos órgãos ou do momento do lançamento na fonte.

## Campos usados

| Campo da API | Uso e tratamento |
| --- | --- |
| `dataPagamento` | Data ISO. A coleta exige data no mês solicitado. |
| `valorPagamento` | Valor em reais. Lido como decimal, com até duas casas decimais. Zero é preservado. |
| `codUnidadeOrcamentaria`, `descUnidadeOrcamentaria` | Código e nome obrigatórios do órgão ou fundo que consta no registro. |
| `numeroPagamento` | Número obrigatório do documento, guardado como texto. Junto ao código da unidade, detecta repetição no conjunto importado. |
| `codNaturezaDespesa`, `descNaturezaDespesa`, `descTipoDespesa` | Classificação da fonte. A consulta conserva as linhas com natureza ausente e as reúne em “Tipo de despesa não informado”. Alguns códigos têm rótulos do portal junto ao nome oficial. |
| `cpfCnpjCredor`, `nomeCredor` | O identificador serve em memória para distinguir o formato de CPF ou CNPJ. A fonte envia o CPF mascarado (por exemplo `***.***.***-12`); esse formato também é tratado como pessoa física. O portal descarta o identificador e guarda o nome somente para formato de CNPJ. Pessoa física aparece com rótulo genérico. Quando o campo não traz CPF nem CNPJ, a página mostra “Não informado no registro”. |
| `numeroEmpenho`, `numeroLiquidacao` | Referências numéricas opcionais do registro. |
| `numeroProcesso`, `linkDeAcesso` | Referências opcionais exibidas para pessoas jurídicas. O link é reconstruído a partir da rota HTTPS conhecida do SEI de Roraima e seus parâmetros públicos de acesso. |
| `descPagamento` | Texto livre potencialmente identificável. O portal descarta o campo. |

Os identificadores pessoais e o conteúdo bruto da resposta ficam fora do banco e dos logs. Falhas registram etapa e classe do erro. A revisão de finalidade, retenção e aviso de privacidade descrita em [Dados e privacidade](dados-e-privacidade.md) permanece pendente para a operação pública.

## Áreas apresentadas

O agrupamento por área é uma classificação editorial do InspectGovRR baseada no código da unidade, conferido no cadastro de unidades da API e nos registros de Pagamento. A regra atual é para 2026. A página lista as unidades cobertas. “Demais órgãos” inclui as unidades importadas sem uma área definida na regra. `area=todos` é o estado inteiro. A composição por unidade não mede a função orçamentária da despesa.

Saúde inclui os códigos `20101` e `20601`. Na coleta de verificação, o Fundo Estadual de Saúde (`20601`) teve registros e a Secretaria de Estado da Saúde (`20101`) apareceu apenas no cadastro de unidades. O agrupamento mantém ambas à vista. Consulte [areas.py](../pagamentos/areas.py) para as unidades de Educação e Segurança Pública.

## Operação

Execute `python manage.py migrate` e depois `python manage.py sync_payments` no ambiente com acesso à API e ao banco. O comando recoleta o ano corrente de janeiro até o mês atual e aceita `--year`, `--month-end` e `--month` (repetível).

Cada mês é a unidade de publicação. Se a fonte devolver 0 registros para um mês que já tinha dados, a coleta é tratada como falha e a versão anterior continua no ar (o job de verificação falha a cada dia e o aviso de atualização não concluída fica visível até alguém agir; para aceitar um mês realmente esvaziado, rode `sync_payments --year A --month M --accept-empty`); um ano sem nenhum registro em janeiro não aparece na lista de anos. A exportação é lida aos poucos, com limite de 32 MiB de JSON por mês, e as linhas são gravadas em lotes dentro de uma transação que substitui o mês. Contagem divergente, registro inválido ou falha de rede desfazem a transação: a versão anterior do mês continua no ar, o mês fica marcado com a falha e a página avisa (`DADOS-003`). Os demais meses seguem; a coleta para após três falhas seguidas. O ano aparece de janeiro até o último mês publicado sem lacuna. O PostgreSQL impede coletas simultâneas para o mesmo ano com um lock de sessão. A situação de cada mês fica no admin.

Com `FIPLAN_PAYMENTS_AUTO_SYNC_ENABLED=True` (desligada por padrão), dois jobs rodam por dia:

- `pagamentos` recoleta primeiro o mês atual e o anterior (`PAYMENTS_HOT_MONTHS=2`) e depois os meses que faltam no ano atual e em qualquer ano já carregado. Em janeiro, inclui dezembro. Uma falha em um mês ou ano não impede os demais: ela é relatada ao final e o job fica marcado como falho.
- `pagamentos-verificacao` compara a contagem da fonte com a de cada mês fechado, recoleta os que divergem e mais um, o de tentativa mais antiga (uma falha conta como tentativa, para o rodízio não travar nele). Um mês com falha não impede a conferência dos outros. A contagem encontra registros incluídos ou removidos; o rodízio encontra valores alterados sem mudança de quantidade, com atraso de até um dia por mês fechado em rodízio, ou seja, até tantos dias quantos forem os meses fechados (hoje, cerca de 23).

Em 16/12/2026, a verificação encontrou registros novos em quatro meses fechados de 2026 em relação à coleta de 12/11. A página mostra duas datas: “Atualizado em”, a da coleta mais antiga entre os meses exibidos, e a da última conferência de contagem (que não detecta valor alterado sem mudança de quantidade). Em 16/12/2026, em um banco local, o job diário levou cerca de 33 s com pico de 96 MiB de memória; a coleta anterior do ano inteiro levava 208 s com 159 MiB. A latência da página no ambiente de publicação ainda precisa ser acompanhada.

A migração que criou a publicação por mês move o conjunto publicado para os meses e apaga as cópias substituídas. Ela não tem reversão: para voltar ao modelo anterior, restaure um backup ou recolete.
