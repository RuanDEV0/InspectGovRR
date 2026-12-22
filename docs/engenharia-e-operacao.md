# Engenharia, erros e operação

## Arquitetura e estrutura

O diagrama e os comandos de execução estão no [README](../README.md#como-o-site-funciona). A regra de dependência é: `integrations/fiplan_api` só faz HTTP; os serviços e mappers de cada módulo validam e publicam dados; modelos persistem; views consultam o banco e montam contexto; templates apresentam. Código compartilhado de formatação, glossário e componentes fica em `portal/`, `templates/components/` e `static/`.

**Consulta à fonte pela página (regra alterada em 16/12/2026).** Uma página pública pode consultar a API Transparência RR **somente pelo proxy com cache** (`LiveSource`), com registro de consultas permitidas, timeout curto, *single-flight*, *circuit breaker*, orçamento de consultas, normalização antes de guardar e última cópia válida em caso de falha. Uma view nunca importa nem chama `FiplanClient` diretamente. Totais e painéis continuam vindo de dados coletados e conferidos pelos jobs. Desenho completo em [Plano técnico da opção D](plano-tecnico-opcao-d.md). **Estado atual:** o proxy não foi implementado e nenhuma página consulta a fonte; todas as páginas leem só o banco. A única consulta ao vivo prevista, os aditivos e fiscais de contratos, foi descartada em 16/12/2026 porque esses detalhes ocupam pouco espaço (1,6 MB para 2.917 contratos) e a página de fornecedor chega a listar 312 contratos. A regra acima segue valendo para uma necessidade futura.

Ao criar um módulo, mantenha URLs, view, serviço, mapper, modelo, template e testes no próprio app quando fizer sentido. Evite mover regras específicas para `integrations` ou duplicar formatação e mensagens. `docs/design-system.md` define a composição da interface.

## Padrão de código

- Python: quatro espaços, sem tabs; nomes `snake_case` para funções/variáveis e `PascalCase` para classes; imports em grupos (biblioteca padrão, terceiros, projeto); linhas e funções curtas quando isso melhorar a leitura. Aplique o mesmo estilo ao arquivo que tocar, sem reformatar módulos alheios sem necessidade.
- Templates: HTML semântico, indentação consistente, componentes reutilizáveis e escape padrão do Django. Não use `safe` em texto da API. CSS compartilhado usa os tokens existentes; JS deve ser progressivo e pequeno.
- Funções devem ter uma responsabilidade clara. Extraia código compartilhado quando duas partes tiverem a mesma regra, não apenas o mesmo formato superficial. Prefira consultas em lote e `select_related`/`prefetch_related` quando evitarem N+1; meça antes de introduzir cache ou abstração pesada.
- Para valores monetários, use `Decimal` e preserve a unidade e o período. Controle ordenação, empates e arredondamento. Não trate `None`, string vazia e zero como equivalentes sem justificativa da fonte.
- Para sincronização, valide a resposta completa antes de substituir um snapshot; use transação para publicação atômica e preserve o último conjunto válido em falha. Limite paginação e tamanho de lotes, com critério de parada claro.

## Dependências

**Regra (decidida em 21/12/2026):** `requirements.txt` fixa **todas** as versões com `==`, diretas e transitivas, para que o site (`Dockerfile`), o ambiente de desenvolvimento (`Dockerfile.dev`) e o GitHub Actions instalem o mesmo conjunto testado. Não use `>=`, `~=`, `<` nem versão livre. Não há hashes (`--require-hashes`); veja a nota de segurança em [README](../README.md#coletas-pelo-github-actions).

- Uma dependência nova entra já com versão exata e, se trouxer pacotes transitivos, estes também são fixados no bloco “transitivas”.
- Para atualizar, faça isso em uma mudança própria, nunca de passagem: `pip list --outdated`, suba uma dependência (ou um grupo coeso, como `psycopg` e `psycopg-binary`) por vez, atualize o `requirements.txt` com a saída de `pip freeze`, leia as notas de versão e rode `python manage.py check` e a suíte completa. Uma atualização maior do Django (por exemplo, 6.0 para 6.1) exige revisar as notas de depreciação e as migrações.
- `pip check` deve passar depois de qualquer alteração.
- As versões do ambiente local (`.venv`) e da imagem (`python:3.13-slim`) podem diferir no Python; se um pacote transitivo exigir versão distinta por interpretador, use marcador de ambiente (`; python_version < "3.14"`) em vez de afrouxar a versão.

- Ferramentas usadas só no desenvolvimento e no CI, como o Ruff, ficam em `requirements-dev.txt`, com a mesma regra de versão exata. Elas não entram na imagem de produção.

## Travas automáticas

**Implementado.** As regras que uma máquina consegue conferir não dependem de leitura:

| Onde roda | O que confere |
| --- | --- |
| Hook do Claude Code (`.claude/settings.json` e `tools/claude_hook.py`) | O arquivo recém-editado, com as regras do projeto e o Ruff. A violação volta ao assistente, que corrige antes de seguir. |
| Suíte (`portal/test_architecture.py`) | O repositório inteiro, exemplos certos e errados de cada regra e se abrir uma página pública sem parâmetros tenta consultar a fonte. |
| GitHub Actions (`.github/workflows/testes.yml`) | Em cada pull request e na `main`: dependências, regras, Ruff, configuração, migrações, estáticos e testes, com `DEBUG=False`. |

As regras ficam em `tools/check_rules.py`, cada uma com a explicação que aparece para quem errar: camadas, coleta chamada em view, texto de exceção em log, comando, banco ou resposta, falha não contida em comando de coleta, escape de HTML, mapper sem a máscara de CPF, `float`, CPF em modelo, admin somente leitura, mensagens no catálogo, funções repetidas, cores fora dos tokens, versões exatas, variáveis de ambiente documentadas e o design system (abaixo). `ruff.toml` cobre estilo, erros prováveis e segurança; não rode `ruff format`, que reformataria módulos alheios.

As regras do [design system](design-system.md) recusam:

| Regra | O que é recusado |
| --- | --- |
| UI-1 | Componente em `templates/components/ui/` sem entrada no catálogo (só na suíte e no CI) |
| UI-2 | `style=` fora de `bar.html` e `stack.html` |
| UI-3 | `include` de `components/ui/` sem `only` |
| UI-4 | Seletor `.ui-*` em CSS fora de `static/css/components/` |
| UI-5 | `<h1>` fora de `page-hero.html` (a página de erro é a exceção) |
| UI-6 | `<script>` escrito no template, fora de `default.html` |
| UI-7 | `@media` com largura diferente de 480, 760 ou 1020 px |

Elas não veem clareza, ordem de leitura, teclado nem a tela renderizada (a [revisão de tela](design-system.md#revisão-de-tela) cobre isso), classes montadas em variável, `include` com o nome em variável nem `@container`.

A dívida anterior está em `EXCEPTIONS`, com um teto por arquivo e o motivo. **Essa lista só diminui:** acima do teto a verificação falha, e abaixo dele a suíte pede para reduzir a exceção.

**Limites:** o hook só vê edições feitas pelas ferramentas Edit e Write do Claude Code, não as feitas por comando de terminal ou por outro editor; nesses casos valem a suíte e o CI. O import sem uso só é cobrado por `ruff check .` e pelo CI. O teste das páginas públicas usa banco vazio e só cobre rotas sem parâmetros. O teto é por arquivo: trocar uma violação antiga por outra da mesma regra, no mesmo arquivo, passa. As regras leem o texto do código, sem executá-lo: um nome diferente ou um caminho indireto pode escapar. Por isso, as travas complementam a revisão. Elas não avaliam clareza do texto, fórmula de cálculo, consulta lenta nem CPF dentro de um texto da fonte: isso continua na revisão.

## Comentários e docstrings

Um comentário deve registrar uma **razão que o código não mostra**, como limitação da API, decisão de privacidade, invariante de integridade ou custo de uma operação. Não narre a próxima linha. Em arquivo essencial, um breve docstring inicial pode explicar sua responsabilidade e sua fronteira. Docstrings de função só são úteis quando contrato, efeito ou limitação não estão claros pela assinatura.

Na revisão, remova comentários gerados automaticamente, placeholders e descrições óbvias. Preserve avisos de segurança e privacidade (por exemplo, risco de CPF na URL de um erro), regras de precedência e peculiaridades reais da fonte. Não altere migrações antigas só para limpar comentários gerados pelo Django.

Auditoria desta rodada: foram retirados cabeçalhos gerados pelo Django, comentário placeholder de admin, descrições óbvias em templates, JavaScript e funções, além de uma estimativa de tempo da API que não tinha medição atual. Permaneceram explicações de segurança, comportamento atípico da fonte e regras de negócio que não são evidentes pela leitura do código.

## Erros e fallback

**Estado atual:** `portal/errors.py` centraliza as mensagens públicas de filtro inválido, `404` e `500`. Algumas páginas têm mensagens próprias para ausência de dados. `/healthz/` retorna `503` quando o banco falha; falhas de coleta são registradas no processo de sincronização. O catálogo de estados de dados e o monitoramento por módulo ainda não estão completos.

**Padrão para mudanças novas:** primeiro identifique o tipo de situação; depois mostre uma frase humana, a consequência e uma ação possível. Um código curto é referência para suporte, nunca substitui a explicação.

| Código de referência | Situação | Mensagem para a pessoa | Próximo passo / comportamento |
| --- | --- | --- | --- |
| `ENTRADA-001` | Ano/mês inválidos | “Selecione um ano e um mês válidos para consultar.” | Manter formulário e orientar correção; não tratar como erro do servidor. |
| `DADOS-001` | Nenhum snapshot importado | “Ainda não há dados importados para esta consulta.” | Mostrar fonte e, quando possível, último período disponível ou outro tema. |
| `DADOS-002` | Filtro válido sem resultado | “Não há registros neste recorte dos dados importados.” | Permitir limpar filtros; não afirmar que o fato não ocorreu. |
| `DADOS-003` | Coleta falhou, snapshot antigo existe | “A última atualização não foi concluída. Você está vendo os dados de [data].” | Manter snapshot válido; exibir data real quando houver sinal confiável da falha. |
| `COMPARACAO-FILTRO` | Ano de comparação indisponível (HTTP 400) | “Escolha um dos anos disponíveis para comparar: [anos].” | Listar os anos que servem. |
| `STATUS-401` | Token do status ausente ou inválido (HTTP 401) | “Informe o token de acesso.” | Sem token configurado, o endpoint responde 404. |
| `DADOS-004` | Comparação sem dois anos com meses encerrados | “Ainda não há dois anos com meses encerrados para comparar.” | Voltar aos pagamentos. |
| `NAVEGACAO-404` | Página ou registro não encontrado | “Não encontramos esta página ou registro.” | Link para a página inicial ou lista do módulo. |
| `SISTEMA-500` | Erro inesperado no site | “Não foi possível abrir esta página agora.” | Sugerir tentar de novo; não expor exceção, credenciais ou dados pessoais. |

O status da API de leitura depende de `JobSetting`, que o agendador regrava no máximo a cada hora (ou na hora, se algo mudar); sem sinal por 2 dias, o status alerta. `DADOS-003` depende de um estado de última falha por módulo. Pagamentos mostra o aviso enquanto algum mês do ano exibido tiver uma falha posterior à sua última publicação. Para coleta, registre etapa, módulo, horário, período, resultado e contagens; não registre payload completo, token ou URL com CPF. Uma exceção técnica pode aparecer em log protegido após sanitização, nunca na mensagem pública. `/healthz/` usa `ok`/`unavailable` porque é uma checagem de infraestrutura, não uma página para leitura cidadã.

Os estados `DADOS-*` estão implementados em Pagamentos. A aplicação nos demais módulos é pendente. Ao adicionar um estado, inclua mensagem em `portal/errors.py` e teste a renderização.

## Testes e revisão de performance

Teste o comportamento que protege a pessoa e os dados, não apenas a implementação interna:

1. **API e normalização:** payload válido, campos ausentes, tipo errado, duplicidade, paginação incompleta, período divergente e valores monetários inválidos.
2. **Persistência:** falha não publica conjunto parcial; coleta repetida é idempotente onde previsto; relações e migrações mantêm integridade.
3. **Páginas:** snapshot presente, ausente e antigo; filtro válido/inválido; fonte, período e linguagem sem acusação. Confirme que a view não importa `FiplanClient`; se uma tela passar a consultar a fonte (hoje nenhuma consulta), teste hit, cópia vencida, falha da fonte, limite de registros e orçamento esgotado pelo `LiveSource`.
4. **Privacidade:** CPF e segredos fora do HTML, URL pública, snapshot e logs; links externos restritos aos domínios aprovados.
5. **Interface:** 320–390 px e desktop, teclado, foco, contraste, texto ampliado, valor longo, conexão lenta e página utilizável sem JavaScript para o conteúdo principal.

Antes de concluir, execute as [travas](#travas-automáticas), os testes afetados e `python manage.py check`; rode a suíte completa quando a mudança cruzar módulos. Relate comandos executados e falhas. Para performance, considere o caminho inteiro: tempo e volume da API, validação, consultas/escritas no banco, custo de renderização, tamanho de HTML/CSS/JS e carregamento no telefone. Reporte o risco concreto com local e impacto, por exemplo “N+1 em detalhe de contratos” ou “coleta de 1.000 detalhes pode ultrapassar o ciclo”; não declare a interface “leve” sem observar payload e comportamento.

## Auditoria e monitoramento

Para cada mudança, a revisão humana deve receber: arquivos e fluxos alterados; hipótese de falha; efeito esperado para a pessoa; como reproduzir e depurar; evidência de teste; risco residual. Um log de sincronização deve permitir responder **qual módulo, qual período, quando, quantos registros, qual etapa e qual resultado**, sem expor dados pessoais.

**Pontos de atenção no estado atual:**

- `JobRun` registra job, situação, horários, contagens e classe do erro de cada coleta agendada. `SyncRun` cobre só a coleta geral manual (`sync_fiplan` e carga inicial). Comandos `sync_*` avulsos não criam `JobRun`; use `run_job` para registrar.
- Pagamentos guarda em `PaymentMonth` contagem, soma, datas de coleta e conferência e a última falha de cada mês; o histórico de execuções está em `JobRun`. O scheduler executa os jobs vencidos em sequência. Uma coleta extensa atrasa os que vêm depois dela.
- Só o job `unidades` usa intervalo configurável; os demais usam 24 horas, com até 3 horas de folga (1/8 do intervalo) para um gatilho diário atrasado ou adiantado. Não documente o intervalo variável como se controlasse todos os módulos. Depois de falha, o job volta a tentar em 6 horas (ou no seu intervalo, se menor).
- O scheduler relê as flags dos jobs no `.env` a cada 15 segundos; configurações carregadas pelo Django exigem reinício. Um bloqueio consultivo do PostgreSQL impede duas execuções simultâneas do mesmo job. Ele não funciona atrás de um pooler em modo transação: os jobs precisam de conexão direta ao banco.
- O cache das páginas fica no banco (`portal_cache`, criado pela migração), compartilhado entre os processos web.
- A coleta de diárias confere contagem e soma antes de publicar. Se a fonte mudar entre as consultas, a execução falha e o conjunto anterior fica no ar até o próximo ciclo. A exportação tem cerca de 17 MB e o cliente usa limite de 60 segundos: acompanhe esse tempo se o volume crescer. Uma `DailySnapshot` antiga, sem resumo, é tratada como dados não importados.
- A coleta de contratos valida a quantidade antes de publicar, mas aditivos/fiscais são graduais (renovados quando o contrato muda ou após 30 dias). Uma página deve diferenciar detalhe ainda não coletado de detalhe comprovadamente ausente.
- Na coleta geral manual, unidades são gravadas antes da etapa de credores. Se credores falharem, a execução fica marcada como falha e o ranking anterior é preservado, mas unidades já atualizadas não são revertidas. Revisar esse limite antes de tratar a coleta geral como publicação inteiramente atômica.
- Exceções podem conter URL, parâmetros ou identificadores. A coleta geral agora persiste apenas etapa e classe da falha; comandos e scheduler imprimem apenas classe e módulo. Ao ampliar observabilidade, mantenha essa barreira e documente onde obter diagnóstico técnico sem expor dados pessoais.
