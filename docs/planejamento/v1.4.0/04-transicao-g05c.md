# Transição de G05-C no Render e Neon

> Registro histórico recuperado em 01/12/2026. As revisões 0045/0046 já foram integradas na PR #508; a base atual está em 0061. Não executar este procedimento histórico nem realizar restore/downgrade com base nele.

**PENDENTE DE DEFINIÇÃO**. A PR [#486](https://github.com/RennaN-C/loadx-smart-logistics/pull/486)
permanece como referência do desenho anterior de uma migration. A expansão e
a contração têm branches distintas. O merge depende de checks nos SHAs de
entrega, evidência de recuperação no Neon e autorização final.

## Compatibilidade confirmada

| Situação | Resultado no PostgreSQL 16 local |
| --- | --- |
| SQL legado sobre `0044` | Gravação e leitura por ator/chave funcionam |
| API de `2bef6071` sobre `20261119_0045` da PR #486 | POST com chave retorna `500` (`23502`) e a distribuição é revertida. Os locks v1 e v2 são independentes sem a ponte |
| Expansão `20261126_0045` | DEFAULT legado temporário, CHECK legado, FKs e PK original. A API de expansão adquire v1 e v2 |
| Contração `20261126_0046` | PK por organização, ator e chave. DEFAULT e CHECK temporários removidos. A API de contração adquire somente v2 |
| DDL com cálculo admitido antes da migration | Nos dois upgrades, o DDL foi confirmado enquanto a API anterior estava na etapa de cálculo. Ela gravou `201` com três volumes e a API nova recuperou o mesmo JSON com `200` |
| Dump e restore em destino local separado | Uma solicitação e três volumes sobreviveram a `0044 → 0045 → 0046 → 0045 → 0044`, com fingerprint da solicitação e contagens iguais em todas as etapas |

`CONFIRMADO`: [expansão `40601d07`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g05c-expand),
31 testes, e [contração `921d66ba`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g05c-contract),
46 testes. `alembic check` passou nos dois heads. Para repetir os quatro
cenários HTTP de cada release, configurar `TEST_DATABASE_URL` para PostgreSQL 16
exclusivo e `LOADX_G05C_PEER_BACKEND` para o diretório `backend` da versão
anterior (`2bef6071` para expansão, `40601d07` para contração), e executar
`python -m pytest tests/integration/test_g05c_rolling_processes.py`.

**RISCO IDENTIFICADO**. O Render Free executa Alembic no build e mantém a API
anterior atendendo até a substituta estar pronta. A sonda configurada é
`/health`, portanto um processo antigo pode continuar saudável para o balanceador
após o schema avançar. O [modo de manutenção nativo](https://render.com/docs/maintenance-mode)
está disponível para web services pagos. Bloquear só a interface Vercel não
protege chamadas diretas à API. Um deploy anterior no Render também não desfaz
a migration. Consulte o [ciclo de deploy](https://render.com/docs/deploys).

## Expand/contract em dois deploys

**CONFIRMADO**. A expansão parte de `20261115_0044`. O build deve aplicar somente
`20261126_0045` antes de subir a API de expansão. O deploy seguinte leva o build a
`20261126_0046` e sobe a API de contração. O teste usa dois checkouts, dois
processos HTTP e um PostgreSQL 16 sintético. Durante a substituição, o processo
anterior aceita `/health`, enquanto `/ready` compara o head e devolve `503` no
processo atrasado. O Render está configurado para sondar `/health`.

1. **Expandir sobre `0044`.** Provar que todas as solicitações e seus pais têm
   ownership legado. Adicionar `organization_id NOT NULL`, com DEFAULT legado
   temporário e CHECK que só admite essa organização durante a ponte. Preservar
   a unicidade `(user_id, request_key)` e criar FKs de organização e membership.
   A API nova envia a organização explicitamente da sessão e filtra consultas
   pelo escopo mesmo durante a ponte. A API antiga vê apenas linhas legadas.
   Confirmar ausência de operação não legada no ambiente compartilhado. A API de
   expansão confere os pais da distribuição na recuperação. A FK composta para
   a distribuição entra em G06-A. Separar os testes A/B em banco próprio.
2. **Coordenar versões no mesmo PostgreSQL.** Enquanto coexistirem versões,
   a API nova usa primeiro o mesmo lock de sessão v1 que a antiga e depois o v2.
   Aquisição e liberação precisam ocorrer na mesma conexão física direta, com
   liberação parcial se o segundo lock falhar. Um cálculo sem chave não é
   recuperável por esse mecanismo. Confirmar no Render que a conexão usada pelo
   runtime é direta, comparando em privado com **Connect → Connection pooling**
   no Neon. O hostname do pooler tem `-pooler` e o modo transacional não suporta
   advisory locks de sessão. Confirmar também a conexão direta para Alembic.
   [Connection pooling do Neon](https://neon.com/docs/connect/connection-pooling)
3. **Contrair só após comprovar a saída da API antiga.** Confirmar SHA, réplicas
   e operações em curso. Guardar o SHA da expansão em **Deploys**, confirmar a
   finalização do deploy anterior e conferir pelos logs de instância que todos
   os processos v1 saíram. Uma resposta isolada do load balancer não comprova
   isso. Trocar a PK para a contextual, retirar o DEFAULT e
   manter o segundo tenant fechado. Remover o lock de ponte apenas depois de
   todos os processos ainda em execução usarem e respeitarem v2. O CHECK legado
   só pode ser removido quando a operação anterior estiver fora de rotação e
   o teste A/B em ambiente isolado estiver previsto para o schema final. A
   aplicação continua bloqueando a segunda organização até o restante de G06–G11.
4. **Separar os releases.** O build executa `alembic upgrade head`. A revisão de
   expansão não pode incluir a contração, G06-A ou G06-B. A contração vai em
   outro deploy, após o gate do item anterior. As revisões candidatas de G06-A
   e G06-B são `20261126_0047` e `20261126_0048`. O head integrado de partida é
   `20261115_0044`.

**RISCO IDENTIFICADO**. As duas migrations adquirem locks de tabela e o Render
pode interromper cálculos longos no encerramento de uma instância. Medir a espera
de DDL e o tempo de drenagem no ensaio autorizado. A recuperação por chave cobre
repetição após falha. Para operação sem chave, a prova de drenagem exige observar
solicitações admitidas por instância, inclusive rotas de plano único.

## Alternativa: janela de manutenção para manter a PR atual

**PENDENTE DE DEFINIÇÃO**. No plano Free, requer primeiro um bloqueio no backend
implantado sobre `0044` e um mecanismo verificável de drenagem. Um gateway pode
cumprir o mesmo papel se estiver na frente de todas as origens, inclusive do
host direto. Não executar merge com base apenas neste runbook.

1. Aprovar janela, responsável, critério de abortar e revisão de destino.
   Preparar uma versão anterior e validar como congelar mutações e jobs antes
   do ponto de restauração. Confirmar que nenhum deploy concorrente está ativo.
2. Bloquear admissão de cálculos nos POSTs de `load-plans` e `load-distributions`
   que criam, comparam, recalculam, otimizam ou reprocessam. Retornar `503` com
   orientação de tentar novamente e reaproveitar a chave existente. O bloqueio
   deve alcançar chamadas autenticadas diretas e fontes internas. Pode manter
   a consulta de recuperação ativa enquanto a API e schema ainda são `0044`.
3. Aguardar todas as operações admitidas, inclusive sem chave. Exigir contagem
   confiável de atividades por instância ou barreira de admissão registrada no
   backend e confirmação de que não existe instância anterior ao bloqueio.
   Conferir ausência de novas admissões e confirmar commit/rollback das em curso.
   Logs incompletos, `pg_locks` ou `pg_stat_activity` sozinhos não provam que um
   cálculo CPU sem chave terminou. Se a drenagem não for demonstrável, abortar.
4. Congelar mutações e jobs que possam gerar gravações após o ponto restaurável.
   Confirmar `0044`, capturar o ponto no Neon e concluir a verificação de backup.
   Aplicar a mudança somente após autorização final. Manter o bloqueio de
   admissão até ver o SHA, `0045`, `/ready`, integridade e a nova API no Render.
5. Validar leitura e recuperação de um resultado legado autorizado. Reabrir
   escritas e otimizações com monitoramento de erros e duplicações. Em falha,
   manter o bloqueio e usar o procedimento de recuperação abaixo.

## Neon: evidência e recuperação

**CONFIRMADO**. O ensaio local restaurou um dump fictício de `0044`, aplicou
`0045` e `0046`, e voltou a `0044`, mantendo o fingerprint da solicitação e
as contagens. O projeto Neon segue pendente de prova de restauração.

**PENDENTE DE DEFINIÇÃO**. O acesso administrativo ao projeto Neon não estava
disponível para esta verificação. Registrar em canal privado a evidência abaixo.

1. Em **Connect**, conferir que a branch, o compute e o database correspondem
   à configuração do Render. Registrar o nome interno da branch e se ela é raiz.
2. Em **Settings → Postgres → History window**, copiar o valor efetivo e o plano.
   Na branch, abrir **Instant restore** ou **Time Travel** e verificar o ponto mais
   antigo realmente selecionável. Registrar o ponto pré-migration em UTC e, se
   disponível, o LSN. Identificar snapshot existente, dump verificável ou histórico
   que cubra o ponto até o fim da janela de rollback.
3. Com autorização específica, em **Branches → Create new branch**, selecionar
   a origem e o ponto histórico, com dados, e criar um destino isolado do Render e
   dos workers. Executar verificação de revisão `0044`, contagens e fingerprints
   das solicitações e distribuição. Guardar apenas totais e resultado da prova no
   relatório público. Se o plano impedir manter o ponto pelo prazo necessário,
   confirmar um backup restaurável com retenção suficiente antes de avançar.

[Estratégias de backup](https://neon.com/docs/postgres/backup-restore/backups) ·
[Retenção do histórico](https://neon.com/docs/postgres/backup-restore/history-window) ·
[Gerenciamento de branches](https://neon.com/docs/manage/branches)

Em falha após um deploy autorizado:

- **Antes do commit da DDL:** verificar se o PostgreSQL reverteu integralmente
  para `0044`. Reabrir a versão antiga só após confirmar schema e tráfego.
- **Expansão aplicada, dados íntegros:** a API `0044` ainda opera sobre o schema
  `0045`. Só remover a coluna depois que as instâncias que a usam saírem.
- **Contração aplicada, dados íntegros:** o rollback do código pode voltar para a
  API de expansão. Para voltar ao código totalmente legado, a contração deve
  primeiro ser revertida sob autorização e com gravações pausadas. A guarda
  rejeita solicitações de outra organização ou colisão da chave antiga antes do DDL.
- **Dados inconsistentes ou perda confirmada:** conservar o estado atual como
  evidência. Restaurar o ponto aprovado em destino isolado, verificar schema e
  dados e obter autorização do operador antes de redirecionar o Render. Avaliar
  a reconciliação dos eventos posteriores ao ponto antes de reabrir escritas.
  O rollback do artefato no Render é separado do restore no Neon.
