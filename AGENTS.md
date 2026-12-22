# Orientação para assistentes neste repositório

Leia [docs/README.md](docs/README.md) antes de mudar código, conteúdo público ou coleta. A arquitetura e os comandos estão no [README.md](README.md). Trate os documentos de `docs/` como regras de produto e revisão; marque explicitamente o que já existe e o que ainda é pendência. Nunca apresente cálculos ou classificações do portal como campos brutos da API Fiplan.

## Antes de escrever

1. Procure o que já existe. Formatação e máscara de CPF: `portal/formatting.py`. Mensagens de erro: `portal/errors.py`. Glossário: `portal/glossary.py`. Admin: `portal/admin_utils.py`. Componentes: `templates/components/`. Cores e espaços: `static/css/tokens.css`.
2. Veja se o arquivo tem achado aberto em [docs/mapeamento-de-fraquezas.md](docs/mapeamento-de-fraquezas.md). Não copie um padrão listado lá como fraqueza.
3. Para um módulo novo, siga a estrutura de `receita_arrecadada/` (menor) ou `pagamentos/` (coleta mensal).
4. Antes de mexer em tela, leia [docs/design-system.md](docs/design-system.md): página de tema estende `templates/module.html` e usa os componentes do catálogo. Se faltar um, crie em `templates/components/ui/`, com CSS em `static/css/components/`, e registre no catálogo no mesmo trabalho.

## Onde cada coisa fica

| Arquivo | Faz | Não faz |
| --- | --- | --- |
| `integrations/fiplan_api/` | HTTP com a fonte | Regra de módulo, banco |
| `*/mappers.py` | Valida e normaliza a resposta; descarta CPF | HTTP, banco |
| `*/services.py` | Coleta, confere e publica em transação | HTML, mensagem pública |
| `*/models.py` | Persiste | CPF, `FloatField` |
| `*/views.py` | Lê o banco e monta o contexto | Consultar a fonte, servir de biblioteca para outro app |
| `*/templates/` | Apresenta, com escape padrão | `safe`, cálculo |

## Regras que mais se perdem

- **Privacidade:** CPF não entra em HTML, URL, snapshot, log nem modelo. Log e `CommandError` levam só `type(exc).__name__`. Texto livre da fonte pode conter CPF, inclusive em nome de empresa: passe-o por `portal.formatting.mask_cpf`, que deixa `***.456.789-**`. Documento, identificador e link usam o texto sem máscara.
- **Entrada:** todo parâmetro de URL é validado antes do banco: tamanho, formato e byte nulo (`\x00`). Filtro inválido nunca vira erro 500.
- **Dinheiro:** `Decimal`, com período e unidade. `None`, vazio e zero são coisas diferentes.
- **Coleta:** valide tudo antes de substituir; em falha, o conjunto anterior continua no ar.
- **Performance:** agregue no banco, evite N+1 e pagine listas. Não carregue um JSON de snapshot inteiro para usar um campo. Meça antes de criar cache.
- **Dependências:** `requirements.txt` fixa todas as versões com `==`, diretas e transitivas. Nunca use `>=`, `~=` ou `<`; ao adicionar ou atualizar um pacote, fixe a versão exata e registre os transitivos com `pip freeze`. Atualize em uma mudança própria, com `pip check`, `manage.py check` e a suíte completa. Ferramentas de desenvolvimento vão em `requirements-dev.txt`, com a mesma regra. Regra completa em [docs/engenharia-e-operacao.md](docs/engenharia-e-operacao.md#dependências).

## Travas

Um hook confere cada arquivo editado com Edit ou Write e devolve a violação: corrija antes de seguir. Edição feita por comando de terminal não passa pelo hook, então rode as verificações. Não aumente `EXCEPTIONS` em `tools/check_rules.py`, não use `noqa` e não afrouxe `ruff.toml` para passar; se a regra não couber no caso, pergunte. Regra nova nas docs que uma máquina possa conferir entra em `tools/check_rules.py`, com exemplos em `portal/test_architecture.py`.

## Pronto quando

```bash
python -m tools.check_rules
ruff check .
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test --parallel 4
```

Além disso: tela mudada conferida em 320, 390 e 1440 px, com a lista de [Revisão de tela](docs/design-system.md#revisão-de-tela); teste do caso válido, do inválido e do vazio; docs atualizadas; e um resumo com o que mudou, o que foi testado, os riscos de dados, privacidade e performance e o que ficou pendente.
