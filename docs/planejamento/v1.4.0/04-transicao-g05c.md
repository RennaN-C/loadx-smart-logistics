# Transição de G05-C no Render e Neon

**PENDENTE DE DEFINIÇÃO**. A PR [#486](https://github.com/RennaN-C/loadx-smart-logistics/pull/486)
aguarda uma transição ensaiada com duas versões da API, evidência de recuperação
do Neon e autorização final. Este procedimento prepara o trabalho. A execução
remota e o merge continuam sujeitos a aprovação.

## Compatibilidade confirmada

| Situação | Resultado no PostgreSQL 16 local |
| --- | --- |
| SQL legado sobre `0044` | Gravação e leitura por ator/chave funcionam |
| SQL legado sobre `0045` da PR | INSERT falha com SQLSTATE `23502` em `organization_id` |
| API de `2bef6071` sobre `0045` | POST para `/api/v1/load-distributions/optimize` com chave retorna `500` e a distribuição é revertida |
| API antiga e nova tentando o mesmo cálculo | Locks `optimize:v1` e `optimize:v2` podem coexistir para o mesmo ator/chave |
| Ponte experimental em transação revertida | DEFAULT legado permite INSERT antigo, CHECK recusa organização não legada com `23514`, e exigir também o lock v1 detecta a execução antiga |
| Schema final da PR | Upgrade e `alembic check` passaram sobre clone sintético com solicitação existente |

**RISCO IDENTIFICADO**. O Render Free executa Alembic no build e mantém a API
anterior atendendo até a substituta estar pronta. A sonda configurada é
`/health`, portanto um processo antigo pode continuar saudável para o balanceador
após o schema avançar. O [modo de manutenção nativo](https://render.com/docs/maintenance-mode)
está disponível para web services pagos. Bloquear só a interface Vercel não
protege chamadas diretas à API. Um deploy anterior no Render também não desfaz
a migration. Consulte o [ciclo de deploy](https://render.com/docs/deploys).

## Opção preferida para reduzir a pausa: expand/contract em dois deploys

**RECOMENDAÇÃO**. Preservar o estado final da PR com contexto obrigatório. A
ponte exige implementação, PR e novos checks antes de qualquer integração.

1. **Expandir sobre `0044`.** Provar que todas as solicitações e seus pais têm
   ownership legado. Adicionar `organization_id NOT NULL`, com DEFAULT legado
   temporário e CHECK que só admite essa organização durante a ponte. Preservar
   a unicidade `(user_id, request_key)` e criar FKs de organização e membership.
   A API nova envia a organização explicitamente da sessão e filtra consultas
   pelo escopo mesmo durante a ponte. A API antiga vê apenas linhas legadas.
   Confirmar ausência de dados não legados no ambiente compartilhado e desenhar
   validação de ownership dos pais para as gravações legadas durante a ponte.
   Separar os testes A/B em banco próprio. A guarda da coluna não comprova por
   si só o ownership dos pais enquanto a FK de G06-A estiver ausente.
2. **Coordenar versões no mesmo PostgreSQL.** Enquanto coexistirem versões,
   a API nova usa primeiro o mesmo lock de sessão v1 que a antiga e depois o v2.
   Aquisição e liberação precisam ocorrer na mesma conexão física direta, com
   liberação parcial se o segundo lock falhar. Um cálculo sem chave não é
   recuperável por esse mecanismo. Testar v1/v2 em dois processos contra o
   mesmo PostgreSQL 16, inclusive erro, timeout, repetição após commit e
   contenção na fronteira de transação. Verificar a política de conexões do Neon
   antes de depender de locks de sessão.
3. **Contrair só após comprovar a saída da API antiga.** Confirmar SHA, réplicas
   e operações em curso. Trocar a PK para a contextual, retirar o DEFAULT e
   manter o segundo tenant fechado. Remover o lock de ponte apenas depois de
   todos os processos ainda em execução usarem e respeitarem v2. O CHECK legado
   só pode ser removido quando a operação anterior estiver fora de rotação e
   o teste A/B em ambiente isolado estiver previsto para o schema final. A
   aplicação continua bloqueando a segunda organização até o restante de G06–G11.
4. **Separar as revisões em releases.** O build executa `alembic upgrade head`.
   Publicar expansão e contração no mesmo commit eliminaria a janela de
   compatibilidade. Reconciliar o encadeamento das migrations `0046` e `0047`
   nas branches dependentes antes de integrar a ponte. Conservar as revisões já
   publicadas. A PR atual permanece como referência do estado final.

Uma eventual ponte com DEFAULT sem CHECK, leitura sem filtro ou somente v2
ficaria vulnerável durante a convivência. A prova acima cobre os mecanismos
isolados. A matriz com duas versões reais da API continua pendente.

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
`0045` e preservou o fingerprint da solicitação. O resultado não certifica o
projeto Neon do ambiente de testes.

**PENDENTE**. Exigir evidência do projeto e da branch corretos no Neon Console
ou via acesso autorizado somente leitura. Registrar a janela de retenção efetiva
e um ponto pré-migration em UTC/LSN. Identificar um snapshot/dump verificável ou
histórico retido que inclua esse ponto. Demonstrar recuperação em clone isolado
mediante autorização específica, com revisão `0044`, contagens e fingerprints
da operação reconciliados. Não guardar conexão, credencial ou dados reais em
docs públicas. Se a retenção expirar antes do fim da janela de rollback, exigir
um backup verificável que cubra esse prazo. Consulte [Backup & Restore](https://neon.com/docs/postgres/backup-restore/backups)
e [History window](https://neon.com/docs/postgres/backup-restore/history-window).

Em falha após um deploy autorizado:

- **Antes do commit da DDL:** verificar se o PostgreSQL reverteu integralmente
  para `0044`. Reabrir a versão antiga só após confirmar schema e tráfego.
- **`0045` aplicado, dados íntegros:** preferir corrigir para frente. Só usar o
  downgrade validado sob autorização e com gravações pausadas. A guarda rejeita
  solicitações de outra organização e conflito na chave anterior.
- **Dados inconsistentes ou perda confirmada:** conservar o estado atual como
  evidência. Restaurar o ponto aprovado em destino isolado, verificar schema e
  dados e obter autorização do operador antes de redirecionar o Render. Avaliar
  a reconciliação dos eventos posteriores ao ponto antes de reabrir escritas.
  O rollback do artefato no Render é separado do restore no Neon.
