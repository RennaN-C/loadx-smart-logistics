# Ocorrências

Registro de avaria, cliente ausente, recusa, atraso e outros eventos.

## G08-A — contenção de leituras por organização

`CONFIRMADO`: preparação local empilhada em G07-A, conforme #416 e o plano
multiempresa. O repository consulta a fronteira pública de viagens para
restringir lookup por UUID, listagem, contagem e projeção de referências à
organização do contexto interno confiável. Não deduz organização do ator nem
aceita seletor por payload/header. Consumidores existentes mantêm contexto
legado; nenhuma operação de segunda organização é habilitada.

`CONFIRMADO`: a seleção de viagens inclui todos os status. Ocorrências de
viagens concluídas/canceladas continuam históricas; não são apagadas nem
reescritas. A consulta por UUID executa SQL com o recorte mesmo se um registro
estrangeiro já estiver presente no identity map.

`RISCO IDENTIFICADO`: este recorte não cria coluna ou FK em `occurrences`, não
altera escrita, status_history, evidências, auditoria ou storage. Integridade
persistida e isolamento completo de G08 continuam pendentes do restante de
G07 e das migrations aprovadas. Não equivale a homologação multiempresa.

## Estado atual

`CONFIRMADO` em G08-B: `20261128_0052` deriva a organização da viagem,
recusa dados históricos divergentes e exige que a entrega opcional pertença
à mesma viagem e organização. As operações HTTP usam a organização validada
da sessão. A segunda empresa permanece fora da operação HTTP.

`CONFIRMADO`: `POST /api/v1/occurrences` registra texto obrigatório e URL de
foto opcional, vinculados a uma viagem e, quando informado, a uma entrega da
mesma viagem.

`CONFIRMADO`: a foto usa somente referência
`mock://occurrences/<identificador>`. O módulo armazena texto e não realiza
upload, armazenamento binário ou acesso a serviço externo.

`CONFIRMADO`: após o commit do registro, o provider mock tenta notificar o
motorista vinculado. A notificação é best-effort e não reverte a ocorrência.

`CONFIRMADO`: `GET /api/v1/trips/{trip_id}/occurrences` consulta o histórico sem
sobrescrever eventos. `LOGISTICS_MANAGER` opera qualquer viagem; `DRIVER`
opera e consulta somente a própria; `ADMIN` apenas consulta.

## Estrutura

- `models.py`: entidades SQLAlchemy do módulo.
- `schemas.py`: contratos Pydantic.
- `repository.py`: consultas e persistência.
- `service.py`: regras e casos de uso.
- `router.py`: endpoints HTTP.
- `domain/`: objetos e regras puras, quando necessário.

Crie somente os arquivos necessários para a ocorrência atual.

## Persistência OC84

`CONFIRMADO`: ocorrência e notificação interna são atômicas. O motorista é
capturado sob lock da viagem; falha no registro da notificação faz rollback da
ocorrência. Depois do commit durável, claim persistente permite uma tentativa mock,
sem reverter o domínio se ela falhar. Savepoints não autorizam envio. Contrato
completo em notifications/README e ADR-041; não há endpoint de notificações novo.
