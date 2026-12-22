# Mapeamento de fraquezas

Revisão do código e das docs feita em 21/12/2026. Cada achado tem código, evidência, risco, situação e correção sugerida. **Situação** pode ser *corrigido*, *removido* ou *aberto*. Na primeira rodada foram corrigidos o erro 500 (S2) e removido o código sem uso. Na segunda, a pedido, S1, S3 e S4. O restante está aberto e precisa de uma mudança própria.

As medições são do ambiente local, com cópia dos dados importados. **Não foram verificados:** o ambiente de produção, vulnerabilidades conhecidas das dependências e o comportamento em navegador.

As [travas automáticas](engenharia-e-operacao.md#travas-automáticas) aceitam a dívida listada aqui com um teto por arquivo (`EXCEPTIONS` em `tools/check_rules.py`). Ao corrigir um achado, reduza ou apague a exceção: a suíte falha se ela sobrar.

## O que resolver primeiro

1. **S5:** banco e web de desenvolvimento abertos para a rede local.
2. **S6:** sem política de segurança de conteúdo.

## Segurança e privacidade

| Código | Achado e evidência | Risco | Situação e correção |
| --- | --- | --- | --- |
| S1 | Textos livres da fonte traziam CPF e apareciam nas páginas: fornecedores (MEI), cargos de diárias e fiscais de contratos. | CPF em claro em página pública, contra [Dados e privacidade](dados-e-privacidade.md). | **Corrigido.** `mask_cpf` em `portal/formatting.py` mostra só `***.456.789-**`, em todos os mappers e no documento de fornecedor pessoa física. As migrações `contratos/0002`, `diarias/0005` e `integrations/0011` mascaram o que já estava gravado. **Limites:** número sem a pontuação de CPF só é mascarado com dígitos verificadores certos (os demais são, em geral, processos SEI); número com traço antes dos dois últimos dígitos é mascarado mesmo que não seja CPF; CPF separado por espaços não é reconhecido; o documento de pessoa física já gravado continua `***.***.***-12` até a próxima coleta de contratos. |
| S2 | Byte nulo na URL (`/pagamentos/?credor=%00`, `/diarias/2026/%00/`) chegava ao PostgreSQL e gerava erro 500 (`DataError`). | Erro provocado por qualquer pessoa e ruído nos logs. | **Corrigido.** Pagamentos responde 400; a ficha de diárias só aceita o identificador de 32 caracteres hexadecimais e responde 404 no resto. |
| S3 | `sync_dailies` não tratava falhas, `sync_payments` só tratava `PaymentSyncError` e a carga inicial não protegia o bloqueio no banco. | URL da fonte ou endereço e usuário do banco no terminal ou log. | **Corrigido.** Os três mostram só a classe do erro; `integrations/test_commands.py` cobre os comandos de coleta. |
| S4 | O README dizia que as coletas não usavam `DJANGO_SECRET_KEY`. Elas a usam para gerar os identificadores públicos com `salted_hmac`. | Endereços públicos mudando entre ambientes; com chave fraca ou conhecida, descobrir CPFs por tentativa. | **Corrigido.** README, workflow e `.env.prod.example` mandam usar a mesma chave; com `DEBUG=False` a chave dos arquivos de exemplo é recusada. **Limite:** outra chave fraca continua aceita. |
| S5 | `docker-compose.dev.yml` publica banco e `runserver` em todas as interfaces; `WEB_BIND_ADDRESS` existe no `.env.dev.example`, mas esse Compose não o usa. | Outra máquina da rede alcança o banco e um site com `DEBUG=True`. | **Aberto, média.** Prefixar as portas com `127.0.0.1`. O roteiro do n8n em contêiner acessa o site por `host.docker.internal` e precisa ser ajustado junto. |
| S6 | Não há `Content-Security-Policy`. Existem um script inline em `templates/default.html` e atributos `style` com larguras calculadas. | Uma falha de escape teria uma barreira a menos. | **Aberto, média.** O Django 6 já traz suporte; começar em modo de relatório. |
| S7 | A ficha de remuneração não enviava `X-Robots-Tag: noindex`; a de diárias já enviava. | Buscadores podiam indexar pessoas pelo nome. | **Corrigido.** As duas fichas enviam o cabeçalho; há teste. |
| S8 | O job com configuração inválida registrava o texto do `ValueError`, e o log do GitHub Actions é público. Uma `DATABASE_URL` mal escrita também aparecia em pedaços no traceback, inclusive da senha. | Valor de configuração ou parte da senha no log. | **Corrigido.** Registra job e classe do erro; a URL inválida é recusada sem repetir o conteúdo. |
| S9 | O admin do modelo legado `Credor` listava `cnpj`, que podia conter CPF. | Dado pessoal visível no admin. | **Removido** com o modelo. |
| S10 | Pendências já documentadas: sem limite de tentativas nem segundo fator no admin; ações do GitHub por tag, não por SHA; dependências sem hash; retenção de dados pessoais indefinida. | Vários. | **Aberto.** Ver [README](../README.md#cuidados-de-segurança) e [Dados e privacidade](dados-e-privacidade.md). |

## Regras de negócio e docs

| Código | Achado | Situação e correção |
| --- | --- | --- |
| R1 | A regra 7 de [Produto e linguagem](produto-e-linguagem.md) proíbe consultar a API durante a navegação; [Engenharia](engenharia-e-operacao.md) permite por um proxy com cache que não existe. O perfil de timeout `live` do cliente está sem uso. | **Aberto.** Escolher uma redação. Hoje nenhuma página consulta a fonte; as travas barram cliente HTTP e chamada de coleta em views. |
| R2 | Filtro inválido responde 400 em Pagamentos e 200 nos demais módulos. Os estados `DADOS-*` não existem em todos os módulos. | **Parcial em 21/12/2026.** As mensagens de Diárias estão em `portal/errors.py`; Contratos e Diárias usam `DADOS-001` sem dados. Falta decidir um único código HTTP. |
| R3 | Regras de Pagamentos moram em `pagamentos/views.py`, e `api/views.py` e `pagamentos/comparison.py` importam de lá. | **Corrigido em 21/12/2026.** Consultas, rótulos e versão dos dados estão em `pagamentos/selectors.py`, e as exceções `CAMADA-2` saíram. |
| R4 | Há 80 cores fixas (hexadecimais, `rgba()` e `hsl()`) fora de `static/css/tokens.css`, em oito arquivos; `ui.css` tem 30 e o mapa de diárias, 11. | **Aberto.** Promover as repetidas a tokens. |
| R5 | A pasta `.idea/`, da máquina de quem desenvolve, está versionada. `static/css/paleta-cores.txt` repete em texto a paleta dos tokens, é publicada com os estáticos e nenhum código a usa. | **Aberto.** Retirar a pasta do Git e ignorá-la; mover a paleta para `docs/` ou apagá-la. |

## Performance

Tempo de resposta local, em milissegundos:

| Página | Sem cache | Com cache |
| --- | --- | --- |
| `/pagamentos/` | 872 | 34 |
| `/pagamentos/?area=saude` | 338 | 117 |
| `/pagamentos/?area=todos` | 819 | 320 |
| `/pagamentos/?area=todos&pagina=500` | 898 | 442 |
| `/pagamentos/comparar/` | 505 | 48 |
| `/contratos/vencendo/` | 111 | 105 |
| `/contratos/` | 85 | 82 |
| Demais páginas | 36 a 60 | 35 a 62 |

| Código | Achado | Correção sugerida (aberta) |
| --- | --- | --- |
| P1 | Em Pagamentos com área escolhida, órgãos, tipos de despesa, totais e lista ficam fora do cache. O paginador repete uma contagem já feita. | **Corrigido em 21/12/2026.** O resumo de cada recorte vai para o cache e o paginador recebe a contagem já feita. A lista continua consultada a cada pedido. |
| P2 | A lista ordena por valor sem índice e pula até a página pedida; o custo cresce com o número da página. | Medir um índice por mês e valor; limitar a última página. |
| P3 | Início e páginas de contratos carregam o JSON inteiro do ano (fornecedores: 566 KB). O início usa só o resumo, de 229 bytes. | **Parcial em 21/12/2026.** A ficha do fornecedor e os vencimentos carregam só os campos que usam. O início lê só o resumo, ou a primeira linha, de cada conjunto. A lista de contratos usa o JSON inteiro. |
| P4 | `/contratos/vencendo/` envia 250 KB de HTML sem paginação. | **Corrigido em 21/12/2026.** 20 contratos por página. |
| P5 | `/api/v1/status/` faz duas consultas por job; os anos publicados são consultados um a um. | Agrupar em uma consulta. |
| P6 | A coleta mensal de Pagamentos mantém a transação aberta durante o download. | Baixar e validar antes de abrir a transação. Medir a memória. |

## Código repetido

| Código | Achado | Correção sugerida (aberta) |
| --- | --- | --- |
| D1 | `money` existe em cinco lugares e `text` em quatro, **com comportamentos diferentes**: só um filtra CPF, só um trata entidades HTML. `percent` e `fold` também se repetem. | Unir em `portal/` com opções explícitas. Comparar o resultado de cada módulo antes de trocar. |
| D2 | A data local de Roraima é calculada em `contratos` e `pagamentos`, com variantes em outros módulos. | Uma função em `portal/`. |
| D3 | O bloqueio do PostgreSQL é implementado em três lugares e a abertura do cliente da fonte se repete em cinco serviços, com uma variante em Pagamentos. | Um auxiliar para cada, em `integrations/`. |
| D4 | O link do SEI é validado por prefixo em contratos e diárias e reconstruído de forma estrita em Pagamentos. | Usar a forma estrita nos três. |
| D5 | `contratos/services.py` importa `httpx` só para reconhecer falha de rede. | O cliente expõe um erro próprio. |

## Removido nesta rodada

- **Tabelas e coleta legadas:** `Daily`, `Credor`, a coleta de diárias v1 (`integrations/sync/dailies.py`, `--include-dailies`, `FIPLAN_SYNC_DIARIAS_ENABLED`) e o seletor que só os testes usavam.
- **Arquivos e estilos sem referência:** `static/img/template-home.png` (1,2 MB), o ícone `megaphone`, duas classes e quatro tokens de CSS.

**Atenção no deploy:** a migração `integrations/0010` **apaga as tabelas** `integrations_daily` e `integrations_credor`. Desfazê-la recria as tabelas vazias. No banco local elas tinham 0 linhas; produção não foi verificada. Antes de publicar, conte as linhas e faça backup se houver algo a conservar:

```sql
SELECT (SELECT count(*) FROM integrations_daily) AS diarias, (SELECT count(*) FROM integrations_credor) AS credores;
```
