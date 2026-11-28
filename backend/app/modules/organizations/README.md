# Organizações — fundação SaaS

Este módulo é proprietário do registro de organizações, memberships, convites e
concessão do proprietário da plataforma.

## Fase 1 — registro e identidade contextual

- `Organization`: organização comercial e estado de ciclo de vida.
- `OrganizationMembership`: vínculo de usuário, papel, perfil customizado,
  motorista e estado dentro de uma organização.
- `OrganizationInvitation`: convite de uso único; somente o hash do token é
  persistido, com expiração, aceite e revogação auditáveis.
- `PlatformOwnerGrant`: concessão singleton para o único proprietário da
  plataforma. A migration não cria nem escolhe automaticamente esse usuário.
- `LEGACY_ORGANIZATION_ID`: identidade estável da organização que recebe os
  dados e usuários já existentes.

Nesta fase, a membership legada espelha os campos de compatibilidade em
`users.role`, `users.custom_profile_id` e `users.driver_id`. O RBAC atual ainda
usa `User`; memberships ainda não autorizam acesso a recursos de negócio.

A sessão recebe `active_organization_id` somente quando o servidor encontra
membership e organização ativas. O valor nunca é aceito de header, query string
ou payload do cliente. Sessões com membership suspensa/removida ou organização
inativa são recusadas.

`CONFIRMADO` (#448): durante esta transição, emissão e resolução de sessões
aceitam exclusivamente a membership ativa de `LEGACY_ORGANIZATION_ID`. Conta
sem membership, sessão sem contexto ou com contexto de outra organização são
recusadas, mesmo que exista outro vínculo ativo. Não há fallback sem tenant nem
seleção automática de outra empresa enquanto os recursos operacionais são globais.

## Limites de segurança desta fase

A aplicação continua operando em uma única organização. Ainda não há endpoints
de solicitação/aprovação, convite, seleção ou troca de empresa. Os agregados
logísticos ainda não possuem `organization_id`; os repositórios ainda não estão
escopados e RLS não foi habilitado. Não cadastrar uma segunda organização nem
ativar multiempresa até concluir o scoping integral de dados, APIs, jobs,
relatórios, anexos, auditoria, notificações e Loxi.

## Concessão inicial do proprietário — ADR-050 / #440

`CONFIRMADO`: a implementação local de bootstrap fica em
`platform_owner_bootstrap.py`, com regra em `platform_owner_service.py` e
persistência em `platform_owner_repository.py`. Não é importada por router nem
executada por startup, seed ou migration. Não há concessão automática.

O comando administrativo é `python -m app.modules.organizations.platform_owner_bootstrap`,
executado a partir de `backend`, somente em operação restrita e autorizada.

| Argumento obrigatório | Finalidade |
|---|---|
| `--user-id` | UUID exato da identidade global existente e previamente verificada |
| `--reason` | Motivo não vazio, até 255 caracteres; persistido no grant, sem reprodução nos logs |
| `--operator-reference` | Referência operacional não secreta do operador responsável |
| `--approval-reference` | Referência não secreta da aprovação externa da mudança |

`CONFIRMADO`: o serviço exige usuário ativo e MFA habilitado, consultados pelo
service público de identidade sob locks de usuário/fator. O advisory lock
transacional global serializa inclusive o primeiro grant quando a tabela ainda
está vazia. Tentativa concorrente é recusada; grant já existente ou estado
histórico ambíguo também são recusados, sem sobrescrita. O banco atribui a data;
`granted_by_user_id` fica nulo somente na concessão inicial, como previsto na ADR.
O comando não cria membership, altera `User.role`, ativa empresa, entitlement
ou acesso a dados logísticos. Não há opção de força ou transferência.

A execução configura os logs de segurança existentes e registra tentativa,
operador, aprovação e resultado com ID da operação; não loga motivo, senha,
segredo MFA ou credenciais. Referências de auditoria aceitam apenas identificadores
curtos sem espaços, e-mail ou controles. A autorização real e a verificação da
titularidade são procedimentos externos, não comprovadas pela simples presença
de uma referência textual.

`RISCO IDENTIFICADO`: antes de executar fora dos testes, o responsável deve
confirmar aprovação explícita, identidade alvo, configuração do banco e captura
protegida do fluxo `loadx.security` pela operação. Persistência do grant e entrega
ao coletor externo não são uma transação única. Em resposta incerta, consultar o
grant e a trilha de operação antes de repetir; grant presente impede reaplicação.
Não tratar logging padrão de desenvolvimento como retenção imutável homologada.

`PENDENTE`: recuperação/transferência break-glass exige duas aprovações e trilha
append-only própria antes de alterar grant existente; não integra o comando de
primeiro provisionamento. A implementação local não significa proprietário real
criado nem libera administração comercial ou segunda organização operacional.
