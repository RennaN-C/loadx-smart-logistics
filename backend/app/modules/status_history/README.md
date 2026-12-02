# Histórico e auditoria

Módulo responsável pelo histórico operacional de status e pela consulta de auditoria da OC97.

## Estrutura

- `models.py`: `StatusHistory` e `AuditEvent`.
- `schemas.py`: contratos internos e resposta unificada da auditoria.
- `repository.py`: persistência e consulta paginada com filtros.
- `service.py`: histórico operacional e auditoria administrativa.
- `record_router.py`: histórico da empresa em `GET /api/v1/record-history`.
- `router.py`: consulta técnica em `GET /api/v1/audit`, restrita ao console LoadX.

## Histórico operacional

- `status_history` continua registrando `ORDER`, `LOAD_PLAN`, `TRIP` e `DELIVERY`.
- mudanças do agregado e do histórico compartilham a mesma transação;
- `changed_by` aponta para o usuário responsável quando a ação é manual;
- ações automáticas podem usar ator nulo;
- repetição idempotente de estado não cria histórico duplicado.

`CONFIRMADO` na revisão candidata `20261129_0054`: `status_history` recebe
`organization_id` a partir do recurso polimórfico verificado e protege o ator
manual com FK para membership. A timeline e a consulta de mudanças de status
recortam a organização da sessão. A referência `(organization_id, id)` fica
disponível para o G10. A auditoria administrativa mista segue em etapa própria.

`RISCO IDENTIFICADO`: a migração recusa referências e atribuições históricas
que não podem ser provadas. Planejar a retirada de escritores antigos, que
omitem a coluna, antes da aplicação remota. Nenhuma segunda empresa é ativada.

## Auditoria administrativa — OC97

`CONFIRMADO` na 0062. O PostgreSQL bloqueia UPDATE, DELETE e TRUNCATE de
`audit_events`. A consulta permanece restrita à organização da sessão. A
trilha `platform_audit_events` tem sua própria proteção e autorização.

- `audit_events` complementa o histórico operacional sem alterar registros existentes;
- a primeira entrega registra `USER_CREATED` e `USER_UPDATED`;
- somente nomes de campos alterados são persistidos; valores pessoais, senhas,
  tokens e payloads completos não são copiados para a auditoria;
- criação/alteração de usuário e respectivo evento administrativo são gravados
  no mesmo commit;
- a consulta unificada é somente leitura e permitida a `ADMIN` e
  `LOGISTICS_MANAGER`;
- filtros por entidade, registro, ator, evento e período são aplicados no backend
  antes da paginação.


## OC90

`CONFIRMADO`: filtros públicos de auditoria também aceitam LOAD_DISTRIBUTION e
LOAD_DISTRIBUTION_PART já persistidos pela OC87. Permissão efetiva reservada
loadx.audit.read não muda. Order registra somente uma transição de primeiro
início e uma de conclusão agregada; Trips/Deliveries têm históricos independentes.
Não há mecanismo paralelo de auditoria nem IDs de domínio em logs operacionais.

CONFIRMADO na candidata 20261129_0059: auditoria administrativa persiste ownership organizacional, filtra a consulta pela organizacao ativa e rejeita entidade ou ator de outra empresa no PostgreSQL.
