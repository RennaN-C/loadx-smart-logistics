CONFIRMADO nesta candidata: o singleton e o bootstrap restrito da PR #500 são consumidos pela [administração global](../platform/README.md), que tem sessão, MFA e auditoria próprios. ADMIN continua contextual; autoridade global não concede acesso logístico.

# Organizações — fundação SaaS

CONFIRMADO nesta candidata: a autorização operacional usa a membership da organização ativa, com papel, perfil e motorista contextuais. A sessão de banco recebe o contexto autenticado antes dos serviços operacionais; queries ORM e gravações preservam esse escopo. A CNH nativa continua um catálogo global protegido. A 0060 registra o snapshot contextual da sessão e a origem institucional da auditoria. As seções de fundação abaixo descrevem as etapas históricas, não um bloqueio atual à empresa B.

Cadastro de homologação: `LOADX_TEST_PROVISIONING=1 python -m scripts.provision_test_organizations --help`. O comando exige confirmação do host/banco por argumentos, UUID da execução e senhas via prompt oculto; não configura infraestrutura ou credenciais externas. Reutilizar o UUID repete o cadastro sem duplicar empresas ou restaurar privilégios alterados. Use o mesmo email nas duas empresas para testar o seletor, com MFA normal.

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

## Resolução interna de contexto — preparação de #441

`CONFIRMADO`: `OrganizationContextService.resolve(user_id, organization_id)` é a
fronteira pública consumida pela emissão e resolução de sessões de autenticação.
O chamador autentica a identidade global; o serviço revalida membership e
organização ativas e devolve `ResolvedOrganizationContext`, snapshot imutável de
organização, vínculo, usuário, papel, perfil e motorista da membership.

A consulta recarrega o vínculo do banco mesmo quando já existe objeto no identity
map. O snapshot anterior não muda ao revalidar; não deve ser reutilizado como
cache de autorização em outra requisição. Contexto ausente ou não legado é
recusado, sem fallback para qualquer outro vínculo ativo do mesmo usuário.

`ResolvedAuthSession.organization_context` é interno: não muda o JSON de login ou
`/auth/me`. A existência de papel no snapshot não migra o RBAC operacional, que
continua usando `User` nesta fase. Não há seleção/troca de empresa, grant de
proprietário, entitlement, nova tabela ou migration nesta fatia.

A regressão específica está em
[`test_organization_context.py`](../../../tests/integration/test_organization_context.py):
isolamento A/B sem fallback, invalidação por suspensão, leitura atual da
membership, snapshot imutável e separação dos campos globais de compatibilidade.
