# v1.4.0 — SaaS multiempresa, licenciamento e cobrança

**Status:** `CONFIRMADO`: implementação incremental autorizada pelo responsável em 14/11/2026, iniciando pela Issue #448 / PR #449. Merge, alteração de banco remoto, deploy, release e ativação de cobrança dependem de autorização explícita. O gateway continua pendente de escolha.

**Escopo:** transformar o LoadX em uma solução SaaS multiempresa, com entrada controlada de clientes, planos comerciais, módulos híbridos, assinaturas, pagamentos automáticos e administração da plataforma.

## 1. Decisões comerciais confirmadas

| Tema | Decisão |
|---|---|
| Cobrança | Automática, por provedor integrado e eventos validados |
| Licenciamento | Híbrido: módulos do plano, adicionais e concessões administrativas controladas |
| Vencimento | Bloqueio imediato ao fim do período efetivamente pago, sem carência |
| Onboarding | Solicitação → aprovação administrativa → contratação/pagamento → liberação |
| Provedores em avaliação | Asaas e Mercado Pago |
| Primeiro provedor | Pendente de avaliação comercial, elegibilidade e homologação |

O pagamento automático descreve a geração e conciliação automatizada das cobranças. O débito também será automático somente quando o meio de pagamento oferecer essa capacidade e o pagador tiver autorizado: cartão recorrente ou Pix Automático elegível. Pix comum e boleto podem gerar cobranças recorrentes sem débito automático; nesses casos, o cliente precisa efetuar o pagamento de cada cobrança.

## 2. LoadX como plataforma SaaS autônoma e modular

**DECISÃO DE PRODUTO (14/11/2026):** o LoadX será o responsável permanente pelo seu próprio núcleo SaaS, sem depender de outra plataforma para identidade, organizações, administração, planos, licenças, pagamentos ou módulos.

### Núcleo LoadX Platform
- Login, MFA, sessões, usuários e identidades globais.
- Empresas, solicitações, aprovações e memberships por organização.
- Administração geral exclusiva do proprietário do LoadX, separada dos administradores das empresas.
- Planos, módulos, limites, adicionais, assinaturas, cobrança e entitlements.
- Auditoria administrativa e integração com gateways.

O papel `PLATFORM_OWNER` será inicialmente concedido apenas a uma identidade autorizada, sem cadastro público nem autoelevação. O bootstrap será um comando administrativo de uso único, fora do fluxo HTTP, exigindo usuário ativo, MFA habilitado, UUID explícito e motivo; a concessão singleton não será semeada por migration. Recuperação/transferência exigirá break-glass com aprovação de duas pessoas e trilha append-only. O proprietário da plataforma não ganha acesso automático a informações operacionais privadas dos clientes.

### Primeiro módulo de negócio
**LoadX Logistics** continua sendo o produto comercial inicial: clientes, produtos, pedidos, frota, motoristas, planejamento e otimização de cargas, carregamento, viagens, entregas e relatórios.

### Módulos para outros nichos
No futuro, o mesmo núcleo poderá atender novas atividades e setores por módulos de negócio próprios, cada um com dados, permissões, limites e entitlements. **Novos nichos não fazem parte da implementação v1.4.0.**

### Papel do 3D
O 3D atual permanece integrado e destacado no planejamento de cargas, exibindo o resultado real do algoritmo, sem decidir ou recalcular validade física no frontend.

No futuro, componentes de visualização 3D poderão ser extraídos para uma capacidade compartilhada, com contratos versionados de cenas, objetos e unidades, reutilizável por outros módulos. Um produto comercial autônomo "LoadX 3D" é hipótese futura e não dá acesso às regras de negócio/otimizador logístico sem o entitlement correspondente.

### Direção técnica
Preservar monólito modular com FastAPI, SQLAlchemy, PostgreSQL e React; separar núcleo SaaS, módulos de negócio e capacidade visual com fronteiras explícitas. Não antecipar microserviços ou novos bancos sem necessidade comprovada.

## 3. Domínios e ownership

| Domínio | Responsabilidade |
|---|---|
| Organizations | Identidade e estado da organização |
| Identity | Conta global do usuário |
| Memberships | Vínculo e papel do usuário em cada organização |
| Platform Operations | Solicitações, aprovação e administração central da plataforma |
| Catalog | Planos, versões, módulos, adicionais e limites |
| Subscriptions | Contratos e períodos de assinatura |
| Billing | Clientes do provedor, faturas, pagamentos e conciliação |
| Licensing | Ciclo de vida comercial e eventos da licença |
| Entitlements | Direitos efetivos de módulos e limites |
| LoadX Logistics | Regras, dados e permissões operacionais |
| Shared 3D (futuro) | Componentes reutilizáveis de visualização, sem substituir a lógica física logística |

A classificação detalhada das 53 tabelas existentes, incluindo dados globais, tenant-owned, herdados, mistos e legados, está registrada na [Matriz de ownership multiempresa](02-matriz-ownership-53-tabelas.md). A matriz é um contrato prévio de implementação e não habilita uma segunda organização.

Permissão logística e entitlement comercial são verificações independentes. Um usuário precisa ter ambas para executar uma funcionalidade: o plano precisa liberar o módulo e o membership precisa autorizar a ação.

## 4. Onboarding de empresas

Fluxo proposto:

1. O interessado envia uma solicitação pública com dados mínimos da empresa e do contato responsável.
2. O sistema valida formato, normaliza e-mail/CNPJ, limita tentativas e verifica o e-mail do contato antes de concluir a análise.
3. A solicitação fica em análise; ainda não existe acesso operacional nem licença.
4. Um operador autorizado aprova ou rejeita a solicitação, registrando ator, horário e motivo.
5. Na aprovação, o sistema cria a organização em estado pendente de contratação e envia um convite seguro ao primeiro administrador da empresa.
6. O convidado aceita o convite. Se já possuir conta global, recebe apenas um novo membership; não é criada identidade duplicada.
7. O administrador escolhe o plano e os adicionais permitidos e conclui o checkout hospedado pelo provedor.
8. O backend recebe e valida o evento do pagamento, consulta o recurso financeiro no provedor e confirma a cobrança.
9. A assinatura passa a ativa, os entitlements são materializados e a organização pode entrar no ambiente operacional.
10. O usuário autentica, seleciona a organização quando possuir mais de uma e entra no LoadX somente após as verificações de membership, estado da organização, licença e permissões.

Estados mínimos da solicitação: SUBMITTED, EMAIL_VERIFICATION_PENDING, IN_REVIEW, APPROVED, REJECTED, CANCELED e EXPIRED. Transições administrativas devem ser auditadas e não podem ser executadas pelo próprio solicitante.

A solicitação pública não cria uma conta privilegiada nem permite escolher o próprio status. A aprovação não libera o sistema; o pagamento confirmado é que ativa a licença.

## 5. Identidade, membership e isolamento

Seguir a ADR-049:
- manter a identidade global separada dos vínculos organizacionais;
- usar membership para armazenar papel e perfil dentro de cada organização;
- permitir que uma identidade participe de várias organizações;
- associar a sessão autenticada à organização ativa, validada no servidor;
- não confiar em X-Company-ID, organization_id de body ou query como autorização;
- trocar de organização revogando ou substituindo o contexto anterior e limpando caches/estado sensível;
- impedir remoção ou rebaixamento do último administrador ativo de uma organização.

O domínio logístico deverá receber organization_id obrigatório em todos os agregados e recursos identificados na ADR-049: clientes, motoristas, caminhões, produtos, pedidos, itens, planejamentos, distribuições, carregamentos, viagens, entregas, ocorrências, anexos, notificações, auditoria, relatórios, agenda, busca, integrações e contexto do Loxi.

As migrations devem:
- criar primeiro a organização legada;
- vincular todos os registros existentes a ela em backfill transacional;
- preservar UUIDs, histórico, auditoria, anexos, notificações e outbox;
- revisar unicidades para escopo organizacional;
- criar FKs compostas que impeçam relacionamentos entre organizações;
- validar contagens antes e depois do backfill;
- manter feature flag desativada até os testes negativos de isolamento passarem.

O escopo por organização na aplicação é obrigatório. PostgreSQL RLS pode ser adotado como defesa em profundidade após prova específica com o pool de conexões, SET LOCAL, papéis de runtime/migration, workers e testes de bypass. Não declarar RLS como proteção efetiva sem comprovar que a role de runtime não pode ignorá-lo.

Jobs, outbox, webhooks, relatórios PDF, anexos, URLs temporárias, busca, cache e Loxi precisam transportar e validar o mesmo contexto organizacional. Nenhum fallback pode selecionar silenciosamente a organização legada.

## 6. Catálogo comercial e licenciamento híbrido

### Planos

Os planos são registros configuráveis, não condicionais espalhadas pelo código. Cada plano publicado referencia uma versão imutável.

Estados de versão: DRAFT, PUBLISHED e RETIRED. Alterar preço, módulos ou limites gera uma nova versão; assinaturas existentes preservam o snapshot contratado até uma alteração contratual explícita.

### Módulos

O catálogo de módulos usa códigos estáveis e metadados:
- código e nome;
- descrição comercial;
- dependências de outros módulos;
- disponibilidade para contratação;
- regras de limite;
- versão mínima do produto, quando necessário.

O plano híbrido combina:
1. módulos incluídos na versão do plano;
2. módulos adicionais recorrentes contratados;
3. concessões administrativas temporárias, com motivo, ator, início e expiração.

Concessões manuais não podem ser permanentes por acidente, não substituem pagamento e precisam de trilha de auditoria. Dependências são validadas no servidor; não é possível liberar um módulo dependente sem seus requisitos.

### Limites

Limites configuráveis por plano podem incluir usuários, caminhões, operações, volume de otimizações, consumo de IA e armazenamento. O catálogo define o valor; serviços de domínio aplicam a regra. Não duplicar limites no frontend.

A visualização 3D atual permanece integrada ao planejamento de cargas. Um futuro módulo reutilizável de visualização 3D dependerá de contratos de cena próprios; não concede automaticamente acesso ao algoritmo ou aos dados logísticos.

### Modelo lógico proposto

| Entidade | Responsabilidade |
|---|---|
| organizations | Empresas |
| organization_memberships | Vínculos e papéis |
| organization_invitations | Convites seguros |
| registration_requests | Solicitações públicas |
| platform_operator_grants | Concessões administrativas globais, inicialmente apenas ao proprietário da plataforma |
| plans | Catálogo de planos |
| plan_versions | Snapshot imutável de preço e regras |
| modules | Catálogo de módulos |
| plan_modules | Módulos incluídos por versão |
| plan_limits | Limites por versão |
| subscriptions | Contrato e ciclo de cobrança |
| subscription_items | Adicionais contratados |
| billing_customers | Identificadores de cliente em cada provedor |
| billing_invoices | Faturas e vencimentos |
| billing_invoice_items | Snapshot de itens e valores |
| payments | Tentativas e recebimentos |
| payment_webhook_events | Inbox idempotente de eventos externos |
| organization_entitlements | Direitos efetivos calculados |
| license_events | Histórico de ativação, suspensão, expiração e concessões |

O nome e o desenho físico definitivos serão revisados com os models existentes antes de criar migrations. Não criar tabela redundante para algo já coberto por uma entidade atual sem justificar a separação.

## 7. Assinatura, fatura e ciclo da licença

A assinatura representa o contrato comercial; faturas representam cobranças de um ciclo; pagamentos representam tentativas/recebimentos; entitlements representam os direitos efetivos.

Estados propostos para assinatura:
- PENDING_PAYMENT: contratação aprovada, aguardando primeiro pagamento;
- ACTIVE: período contratado e pago vigente;
- PAST_DUE: tentativa de renovação falhou, mas o período já pago ainda não terminou;
- CANCELED: renovação encerrada; acesso permanece somente até o fim do período já pago, salvo suspensão administrativa;
- EXPIRED: período pago terminou sem renovação confirmada;
- SUSPENDED: suspensão administrativa explícita.

Estados financeiros devem distinguir PENDING, AUTHORIZED, PAID/CONFIRMED, FAILED, CANCELED, REFUNDED e CHARGEBACK, respeitando o vocabulário e o mapeamento de cada gateway.

Campos temporais devem usar UTC e distinguir:
- period_start;
- period_end / paid_through_at;
- invoice_due_at;
- paid_at;
- canceled_at;
- suspended_at.

### Regra de vencimento imediato

Acesso comercial válido exige que o instante atual do banco seja anterior a paid_through_at, além de organização ativa, assinatura elegível e entitlement do módulo habilitado.

- Não existe período de carência após paid_through_at.
- Cobrança pendente não prorroga a licença.
- Pagamento confirmado antes do limite renova o período conforme o contrato.
- Pagamento confirmado depois do bloqueio pode reativar o acesso após reconciliação e validação do estado da assinatura.
- Cancelamento de renovação não apaga o período já pago.
- Suspensão administrativa pode bloquear imediatamente, mesmo com período pago, desde que motivo e ator sejam auditados.
- Vencimento nunca apaga dados operacionais.

A data de vencimento comercial e o período pago precisam ser apresentados claramente ao cliente. Não usar o horário local do navegador para decidir bloqueio.

## 8. Provedores de pagamento

### Comparativo preliminar (fontes públicas consultadas em 14/11/2026)

| Critério | Asaas | Mercado Pago |
|---|---|---|
| Assinatura recorrente por API | Sim; boleto/Pix geram cobrança por ciclo, cartão pode ser automático | Sim; `preapproval` documentado com cartão tokenizado; meios offline exigem validação específica |
| Pix pago manualmente | Sim; cobrança de cada ciclo, pagador confirma | A página de Assinaturas menciona Pix, mas a disponibilidade exata na API precisa ser confirmada no Sandbox |
| Boleto recorrente | Sim; o pagador paga cada fatura | Há divergência entre visão comercial e referência de meios de pagamento; não assumir sem homologação |
| Débito automático via Pix | Pix Automático após autorização e elegibilidade da conta PJ | Não identificado no produto de Pagamentos Automáticos |
| MIT sem CVV | Não é o mesmo produto; cartão recorrente depende da assinatura | Produto separado com cartão armazenado e habilitação comercial |
| Tarifas públicas de referência | Pix/boleto variaram entre visualizações da página; tarifa efetiva deve ser consultada na conta. Cartão padrão a partir de R$ 0,49 + 2,99% | Checkout público: Pix 0,99%; cartão 3,98%–4,98%; boleto R$ 3,49–3,99 em páginas/condições diferentes |
| Webhook | Token de acesso do webhook | Assinatura HMAC |
| Seleção final | Pendente de condição comercial e elegibilidade reais | Pendente de condição comercial, habilitação e Sandbox |

### Asaas

A API oferece cobranças e assinaturas recorrentes. Em assinaturas, boleto e Pix geram uma cobrança por ciclo que o pagador precisa liquidar; o QR Code Pix na fatura não representa débito automático. Cartão de crédito pode ser cobrado automaticamente nas datas configuradas.

O Pix Automático é um produto separado. Exige autorização prévia do pagador; o primeiro QR Code reúne pagamento inicial e consentimento. A autorização só deve ser usada depois de confirmada como `ACTIVE`. A API permite `paymentCreationMode = MANUAL` (a aplicação cria as cobranças) ou `SUBSCRIPTION` (o Asaas as gera pela assinatura).

A documentação atual lista como critérios de elegibilidade: conta PJ aprovada, sem pendências cadastrais, CNPJ ativo há pelo menos seis meses e sem restrições relacionadas ao Pix. A elegibilidade pode mudar e deve ser acompanhada por webhook.

**Tarifas públicas e variação por visualização**:
- Pix e boleto: as visualizações oficiais consultadas em 14/11/2026 retornaram valores diferentes (R$ 1,59/R$ 0,79 e R$ 2,15/R$ 1,08; o índice da página também exibiu R$ 1,99/R$ 0,99). Não tratar um desses pares como tarifa universal ou contratada.
- Pix Automático não tem taxa adicional própria segundo o FAQ oficial; aplicam-se as taxas padrão de recebimento Pix da conta. A tarifa válida para o LoadX deve ser consultada no painel Asaas em **Menu do usuário → Taxas**.
- Cartão de crédito: R$ 0,49 + 2,99% à vista; R$ 0,49 + 3,49% de 2 a 6 parcelas; R$ 0,49 + 3,99% de 7 a 12; R$ 0,49 + 4,29% de 13 a 21. A página também exibe percentuais promocionais menores para novos clientes, sujeitos às regras e ao prazo promocional.
- A página informa que as condições aplicadas ao contrato podem diferir das tarifas públicas. Antecipação também tem custo e análise próprios.

Fontes:
- https://docs.asaas.com/docs/assinaturas
- https://docs.asaas.com/docs/faq-assinaturas
- https://docs.asaas.com/docs/pix-automatico
- https://docs.asaas.com/docs/faq-2
- https://docs.asaas.com/docs/eventos-para-pix-autom%C3%A1tico
- https://central.ajuda.asaas.com/hc/pt-br/articles/41912520942235-Quais-s%C3%A3o-as-taxas-do-Pix-Autom%C3%A1tico-no-Asaas
- https://www.asaas.com/precos-e-taxas

### Mercado Pago

A solução pública de Assinaturas descreve recorrência e menciona Pix e boleto. Porém, a referência técnica de assinatura com plano associado usa `card_token_id`, enquanto a tabela geral de meios de pagamento marca boleto como indisponível para Assinaturas. Essa diferença de escopo precisa ser esclarecida na conta e no Sandbox antes de prometer Pix/boleto pela API. Até a homologação, não classificar esses meios como débito automático.

O produto separado **Pagamentos Automáticos (Payments API)** permite MIT com cartão armazenado, sem solicitar CVV a cada cobrança. Exige conta de vendedor, contato comercial e habilitação específica da aplicação. É uma solução de cartão, não Pix Automático.

**Tarifas públicas de referência para Checkout online**:
- Pix: 0,99% com disponibilização imediata.
- Uma visualização da página oficial exibia cartão a 4,98% na hora, 4,49% em 14 dias ou 3,98% em 30 dias; boleto a R$ 3,49 em até três dias.
- Outras visualizações públicas exibiram 4,48% em 14 dias, 2,95% em 30 dias e boleto a R$ 3,99. Confirmar valores e prazos no painel da conta.
- Esses valores não são uma proposta comercial para a API de Assinaturas ou Pagamentos Automáticos; os custos e prazos efetivos devem ser consultados na conta.

Fontes:
- https://www.mercadopago.com.br/developers/pt/docs/subscriptions/overview
- https://www.mercadopago.com.br/developers/pt/reference/online-payments/subscriptions/overview
- https://www.mercadopago.com.br/developers/pt/docs/subscriptions/integration-configuration/subscription-associated-plan
- https://www.mercadopago.com.br/developers/pt/docs/sales-processing/payment-methods
- https://www.mercadopago.com.br/developers/pt/docs/automatic-payments/overview
- https://www.mercadopago.com.br/developers/pt/docs/automatic-payments/prerequisites
- https://www.mercadopago.com.br/ferramentas-para-vender/check-out

### Recomendação

Asaas continua como candidato preliminar quando Pix Automático é requisito, mas depende de elegibilidade real da conta. Mercado Pago continua como alternativa para cartão recorrente/MIT se houver habilitação comercial. Não há vencedor financeiro sem as condições contratadas, os prazos de liquidação e o volume/ticket do LoadX.

A decisão final exige:
- proposta comercial/tarifário aplicado à conta do LoadX;
- confirmação de elegibilidade para Pix Automático ou habilitação de Pagamentos Automáticos;
- custos de estorno, chargeback e antecipação;
- prazos de liquidação e disponibilidade de saldo;
- retentativas e regras de cobrança recusada;
- limites de API, suporte e processo de homologação;
- teste ponta a ponta de checkout, primeira cobrança, renovação, recusa, reembolso, webhook e cancelamento.

Tarifas promocionais e preços públicos de Checkout não são diretamente comparáveis a taxas negociadas ou produtos avançados. Não fixar preço do LoadX sem confirmar a condição comercial efetiva da conta.

## 9. Arquitetura de integração de pagamento

Criar uma porta de domínio BillingGateway e adapters independentes por provedor. O domínio não importa SDK nem conhece payload específico do Asaas/Mercado Pago.

Operações mínimas da porta:
- criar ou localizar cliente no provedor;
- criar checkout de primeira contratação;
- criar/gerenciar recorrência quando suportada;
- consultar pagamento, fatura e assinatura;
- cancelar renovação ou assinatura;
- validar autenticidade de webhook;
- normalizar evento externo para evento interno.

O primeiro release integra somente um provedor. O segundo adapter poderá ser implementado sem alterar regras de assinatura ou licença. Não migrar tokens/cartões entre provedores automaticamente; mudança de provedor exige novo consentimento/checkout quando aplicável.

### Segurança e consistência

- Preferir Checkout hospedado/tokenização do provedor. O LoadX não armazena PAN ou CVV.
- Segredos de API ficam somente no backend/secret manager, nunca no frontend, logs ou repositório.
- Cada criação de checkout/cobrança usa chave de idempotência e referência interna estável.
- O retorno do navegador não confirma pagamento.
- Webhook é público apenas no sentido de não usar sessão do usuário; exige autenticação criptográfica/token específica do provedor.
- Persistir o recebimento do evento antes de trabalho demorado e responder rapidamente.
- Deduplicar por provedor + identificador externo do evento; quando não existir ID estável, usar chave de deduplicação definida pelo adapter.
- Consultar o recurso financeiro no provedor antes de marcar pagamento como confirmado.
- Processar mudanças de pagamento, fatura, assinatura e entitlement em transação consistente.
- Reprocessamento é seguro e idempotente; eventos fora de ordem não podem reativar assinatura cancelada/suspensa indevidamente.
- Manter reconciliação periódica para detectar eventos perdidos e divergências.
- Não armazenar payload bruto com dados sensíveis sem necessidade; preferir metadados mínimos, hash, IDs externos e resultado de validação.

Endpoint proposto: POST /api/v1/billing/webhooks/{provider}. Endpoints administrativos e do cliente ficam autenticados e respeitam RBAC, membership e entitlement.

## 10. Contratos de API candidatos

Os caminhos finais serão versionados em docs/05 antes da implementação.

| Área | Operação candidata |
|---|---|
| Cadastro público | POST /public/registration-requests |
| Administração | GET /platform/registration-requests |
| Aprovação | POST /platform/registration-requests/{id}/approve |
| Rejeição | POST /platform/registration-requests/{id}/reject |
| Empresas | GET /platform/organizations |
| Suspensão | POST /platform/organizations/{id}/suspend |
| Catálogo público | GET /catalog/plans |
| Assinatura da empresa | GET /billing/subscription |
| Checkout | POST /billing/checkout |
| Faturas | GET /billing/invoices |
| Entitlements | GET /organizations/current/entitlements |
| Convites | POST /organizations/current/invitations |
| Troca de organização | POST /auth/organization-context |
| Webhook | POST /billing/webhooks/{provider} |

Nenhum endpoint pode confiar em organization_id fornecido livremente pelo cliente para decidir acesso. A organização vem do contexto autenticado e validado.

## 11. Interfaces

### Administração geral da plataforma LoadX

- Dashboard comercial e operacional;
- solicitações de cadastro e análise;
- organizações e estado de cada conta;
- catálogo de planos, versões, módulos e limites;
- assinaturas, licenças e concessões temporárias;
- faturas, pagamentos, falhas e conciliação;
- auditoria da plataforma;
- saúde dos adapters e fila de webhooks.

O proprietário da plataforma é separado dos administradores de cada empresa. Não existe cadastro público de operador, autoelevação ou acesso operacional irrestrito aos dados dos clientes. Acesso excepcional de suporte deve ser temporário, justificado e auditado.

### Portal da empresa

- plano e módulos contratados;
- usuários e convites da organização;
- assinatura e período pago;
- próxima cobrança;
- faturas e pagamentos;
- atualizar meio de pagamento pelo fluxo seguro do provedor;
- contratar adicional permitido;
- cancelar renovação;
- avisos de vencimento e estado da licença.

### Navegação operacional

O frontend pode ocultar módulos sem entitlement para melhorar a experiência, mas isso não é segurança. O backend deve aplicar entitlement e permissão em cada rota, service e ação.

## 12. Plano de entregas e dependências

| Fase | Entrega | Dependência / gate |
|---|---|---|
| 0 | Inventário de tabelas, rotas, jobs e contratos do núcleo SaaS; ADRs revisadas; avaliação comercial dos gateways | Antes de migrations |
| 1 | Organizações, memberships, sessão contextual e backfill do legado | Fase 0; testes cross-tenant |
| 2 | Solicitação pública, verificação de e-mail, análise, aprovação e convite do primeiro administrador | Fase 1 |
| 3 | Catálogo versionado, módulos, adicionais, limites e serviço de entitlements | Fases 1 e 2 |
| 4 | Assinaturas, faturas, pagamentos e máquina de estados da licença | Fase 3 |
| 5 | Adapter do provedor escolhido, checkout, webhooks, idempotência e reconciliação | Fase 0 e 4 |
| 6 | Painel geral do LoadX e portal financeiro do cliente | Contratos de API das fases 2–5 |
| 7 | Homologação, teste de isolamento, segurança, carga, recuperação e piloto com duas organizações | Todas as fases |

A ordem detalhada de execução pode sobrepor trabalho de interface e documentação, mas a liberação comercial depende de todos os gates anteriores.

## 13. Critérios globais de aceite

### Multiempresa e identidade
- Usuário com múltiplas memberships escolhe organização antes de acessar dados.
- A troca de organização invalida o contexto anterior e limpa cache/estado.
- A, B nunca acessa registros, arquivos, relatórios, auditoria, busca ou Loxi de B, mesmo usando UUID conhecido.
- FKs compostas impedem relacionar entidades de organizações diferentes.
- Jobs, workers, outbox, anexos e relatórios preservam o tenant.

### Onboarding e administração
- Solicitação não cria acesso operacional.
- Somente operador autorizado aprova/rejeita.
- Aprovação cria convite seguro e organização pendente de pagamento.
- Convites são expiráveis, revogáveis, de uso único e auditados.
- Membership existente é reutilizada sem duplicar usuário global.

### Catálogo e licença
- Plano publicado é imutável; alteração gera nova versão.
- Módulos adicionais e dependências são validados no backend.
- Limites são aplicados no backend e não apenas na interface.
- Override tem motivo, ator, início e expiração.
- Licença expira no instante definido sem carência; dados não são apagados.

### Pagamento
- Webhook inválido não altera pagamento ou licença.
- Evento repetido não duplica pagamento, fatura ou renovação.
- Redirect de sucesso não ativa licença.
- Pagamento só é confirmado após validação e consulta ao provedor.
- Evento atrasado ou fora de ordem não reativa contrato cancelado/suspenso incorretamente.
- Pagamento confirmado após expiração reativa conforme estado contratual.
- Reconciliação detecta eventos perdidos e divergências.
- Nenhum dado bruto de cartão é armazenado.

### Qualidade e publicação
- Migrations testadas em PostgreSQL 16 com upgrade, backfill, rollback seguro e reconciliação.
- Pytest, Ruff, Vitest, TypeScript, ESLint, E2E e CI aprovados.
- Testes negativos cross-tenant obrigatórios.
- Sandbox do provedor validado para aprovação, recusa, duplicata, atraso, cancelamento, reembolso e chargeback.
- Piloto com duas organizações isoladas e dados não confidenciais.
- Nenhum deploy, release ou ativação de cobrança real sem autorização explícita e checklist de produção aprovado.

## 14. Decisões ainda pendentes

1. Definir contratos entre o núcleo SaaS e módulos setoriais, com caminho para evolução futura do 3D sem comprometer a logística.
2. Escolher o gateway inicial após comparar propostas comerciais e homologar os fluxos reais.
3. Definir preços, ciclos mensais/anuais, descontos e política de reajuste.
4. Definir período de teste gratuito, se haverá.
5. Definir política de cancelamento imediato versus fim do período pago.
6. Definir tratamento comercial de reembolso, chargeback e inadimplência após o bloqueio.
7. Definir pró-rata ao adicionar/remover módulos no meio do ciclo.
8. Definir documentos fiscais e integração de emissão de NFS-e, se necessária.
9. Definir política de retenção e exportação dos dados após encerramento da empresa.

Nenhuma dessas pendências autoriza inventar comportamento no código. Devem virar decisão explícita antes do contrato afetado.

## 15. Limites desta entrega documental

Este planejamento não altera o comportamento do LoadX. Não cria tabelas, não modifica autenticação, não altera os dados existentes, não integra gateway, não habilita multiempresa, não executa migration, não altera secrets e não realiza deploy ou release.

A implementação começa por Issues pequenas, com responsável, contrato, critérios de aceite e testes definidos, respeitando a branch desenvolvimento e os gates de revisão do repositório.


## 16. Rastreamento no GitHub

Epic: [#439 — Plataforma comercial e licenciamento do LoadX](https://github.com/RennaN-C/loadx-smart-logistics/issues/439)

- [#440 — Gate: contratos da plataforma e gateway](https://github.com/RennaN-C/loadx-smart-logistics/issues/440)
- [#441 — Fundação multiempresa e migração legada](https://github.com/RennaN-C/loadx-smart-logistics/issues/441)
- [#442 — Onboarding, aprovação e convites](https://github.com/RennaN-C/loadx-smart-logistics/issues/442)
- [#443 — Catálogo de planos, módulos e limites](https://github.com/RennaN-C/loadx-smart-logistics/issues/443)
- [#444 — Assinaturas, entitlements e vencimento](https://github.com/RennaN-C/loadx-smart-logistics/issues/444)
- [#445 — Gateway, checkout, webhooks e conciliação](https://github.com/RennaN-C/loadx-smart-logistics/issues/445)
- [#446 — Painel de plataforma e portal financeiro](https://github.com/RennaN-C/loadx-smart-logistics/issues/446)
- [#447 — Homologação e piloto](https://github.com/RennaN-C/loadx-smart-logistics/issues/447)

A Issue [#430](https://github.com/RennaN-C/loadx-smart-logistics/issues/430) permanece independente e não faz parte deste épico.


## Situação da implementação — auditoria de 19/11/2026

`CONFIRMADO`: a base auditada de `desenvolvimento` é
`2bef6071bf76053e2358f2f182097db59513b47c`. A fundação foi integrada pela
PR #449; G01 (#463), G02 (#471), G03-A (#467), G03-B1 (#470), G03-B2 (#479),
G04 (#475), G05-A (#478) e G05-B (#481) já foram integrados. O head Alembic
dessa base é `20261115_0044`. Esses grupos não devem ser reimplementados.

`CONFIRMADO`: a [CI pós-merge da base](https://github.com/RennaN-C/loadx-smart-logistics/actions/runs/43907737842)
terminou com sucesso. Essa execução não comprova, por si só, o Quality Gate
do SonarCloud, o deploy ou a homologação multiempresa. Cada PR seguinte precisa
validar seus próprios checks no SHA final.

Os estados abaixo distinguem a funcionalidade existente da evolução solicitada.
**CONCLUÍDO** exige implementação, testes e integração; trabalho local permanece
**EM ANDAMENTO**. P0 corresponde à fronteira de isolamento; P1 às evoluções
dependentes e à homologação. As letras dos agentes identificam responsabilidades
da missão, sem indicar que todas as frentes estejam executando simultaneamente.

| Funcionalidade | Estado atual | Evidência no código ou histórico | Trabalho restante | Dependências | Prioridade | Agente responsável |
|---|---|---|---|---|---|---|
| Fundação e G01–G05-B | `CONFIRMADO`: integrados na base auditada | PRs #449, #463, #471, #467, #470, #479, #475, #478 e #481; migrations até `20261115_0044` | Preservar comportamento e repetir regressões nas próximas etapas; não confundir isolamento parcial com liberação multiempresa | Gates de cada nova PR | P0 | A — backend/dados |
| G05-C: idempotência do otimizador | **EM ANDAMENTO**, expansão e contração implementadas em branches separadas | `backend/app/modules/load_planning/optimization_repository.py`, `distribution_models.py`; Issues #485 e #476 | Validar os SHAs de entrega e o backup do Neon, retirar todas as instâncias antigas antes da contração | G05-B; FK composta da distribuição após G06 | P0 | A — backend/dados, coordenador |
| G06: distribuições e carregamentos | **EM ANDAMENTO**, G06-A/B preservados em branches remotas | `load_planning/distribution_models.py`, `distribution_repository.py`; `loading/models.py`, `repository.py` | Ownership das seis tabelas, backfill, FKs compostas, filtros e validação de volumes/partes no mesmo tenant | G05-C; cadastros, pedidos e planos isolados | P0 | A — backend/dados |
| G07: viagens, entregas e cancelamentos | **EM ANDAMENTO**, G07-A publicado com isolamento de viagens | `deliveries/models.py`, `repository.py`, `interruption_service.py`, `cancellation_service.py` | Organização nas relações e idempotência das entregas; preservar transações e histórico de cancelamento/interrupção | G06 | P0 | A — backend/dados; B — segurança |
| G08: histórico, ocorrências e evidências | **EM ANDAMENTO**, recorte de leituras de ocorrências | `status_history/models.py`, `repository.py`; `occurrences/models.py` | Validar referências polimórficas, autoria, evidências, storage e downloads por organização | G07 | P0 | A — backend/dados; B — segurança |
| G09: anexos e auditoria | **EM ANDAMENTO**, verificador offline em revisão | `attachments/models.py`; `status_history/models.py` (`audit_events`) | FKs e downloads contextuais; separar auditoria PLATFORM/ORGANIZATION e preservar origem no backfill aprovado | G07–G08; matriz de ownership | P0 | A — backend/dados; G — qualidade |
| G10: notificações, preferências e outbox | **EM ANDAMENTO**, API administrativa limitada ao contexto legado | `notifications/models.py`, `outbox_models.py` | Preferências SECURITY globais e operacionais por membership; tenant em destinatários, deduplicação, workers e retries | G07–G09 | P0 | A — backend/dados; G — qualidade |
| G11: comandos externos e importações | **EM ANDAMENTO**, fronteiras de sessão e integração implementadas | `external_commands/models.py`; `registration_imports/models.py` | Chaves por organização, contexto nos processamentos e validação de cada cadastro importado | Cadastros isolados; G10 | P0 | A — backend/dados; G — qualidade |
| Login, troca de empresa e RBAC contextual | **EM ANDAMENTO**, resolução interna de contexto publicada | `organizations/models.py`; `auth/dependencies.py`; verificações de `User.role` nos consumidores | Seletor, substituição da sessão, permissões por membership, último administrador e limpeza de estado/cache | G01–G11 e testes negativos; licença antes da liberação comercial | P1 | B — identidade/segurança; F — frontend |
| Onboarding, catálogo, assinaturas e portais SaaS | **PENDENTE**; núcleo comercial ainda não implementado | Models da fundação em `organizations`; contratos aprovados nas ADR-050/051 e Issues #442–#446 | Implementar os domínios comerciais, bootstrap seguro e portais separados; backend deve validar RBAC e entitlement independentemente | Isolamento; contratos das Issues #439–#447 | P1 | C — plataforma SaaS; F — frontend |
| Gateway de pagamentos | **BLOQUEADO** para adapter/homologação por escolha comercial; contratos e simulações podem avançar | ADR-051; Issue #445 | Interface desacoplada, persistência e testes simulados; depois adapter e Sandbox do provedor escolhido | Núcleo comercial; decisão entre Asaas e Mercado Pago | P1 | C — plataforma SaaS; proprietário decide provedor |
| Loxi | `CONFIRMADO`: chat e ferramentas de leitura implementados; **PENDENTE** de evolução multiempresa e escrita confirmável | `assistant/service.py`, `capabilities.py`, `context.py`; `load_planning/assistant_diagnostics.py` | Revalidar consultas, diagnósticos e permissões por organização; adicionar ações autorizadas, prévia, confirmação, idempotência e auditoria | G01–G11; RBAC e entitlements | P1 | D — Loxi; B — segurança |
| Otimizador e escalabilidade | `CONFIRMADO`: engine determinística e limite público de 200 volumes preservados | `load_planning/optimizer/`; `backend/benchmarks/benchmark_scalability.py`; evidências da Issue #430 | Medir 500/1.000 em isolamento e concorrência; definir orçamento efetivo da API, cancelamento e segurança antes de ampliar limite | Capacidade medida; recuperação idempotente; decisão dos gates | P1 | E — algoritmo; G — qualidade |
| Planejamento e visualizador 3D | `CONFIRMADO`: seleção cena/lista, câmeras, materiais e cleanup existentes | `frontend/src/features/load-visualization/components/LoadScene.tsx`, `LoadViewer.tsx`; `hooks/useTruckCabModel.ts` | Preservar PRs #461/#483; verificar WebGL, cenas grandes, acessibilidade e integração entre planos/caminhões | Payload isolado; testes de navegador | P1 | E — 3D; F — UX; G — qualidade |
| Status, experiência completa e homologação | **PENDENTE** de auditoria ponta a ponta; fluxos e projeções existentes | `deliveries/cancellation_service.py`; `load_planning/distribution_service.py`; `frontend/src/features/load-planning/components/PlanHistory.tsx` | Reproduzir divergências antes de alterar regras; testar cancelamentos, filtros, responsividade, duas empresas, segurança e recuperação | Ondas anteriores; CI/Sonar e Sandbox | P1 | F — UX; G — qualidade |

### Próxima migration e gate de G05-C

`CONFIRMADO` (28/11/2026): `desenvolvimento` permanece em `2bef6071`, com
Alembic `0044` no repositório. A [PR #486](https://github.com/RennaN-C/loadx-smart-logistics/pull/486)
segue aberta, com [CI #1309](https://github.com/RennaN-C/loadx-smart-logistics/actions/runs/44646932255)
e SonarCloud aprovados em `e1d16b0a`. A prova de coexistência em PostgreSQL 16
reproduziu a falha da gravação legada após `0045` e a independência dos locks
v1/v2 da revisão original. A [expansão `40601d07`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g05c-expand)
passou em 31 testes, incluindo quatro cenários HTTP com duas versões e o mesmo
PostgreSQL 16. A [contração `921d66ba`](https://github.com/RennaN-C/loadx-smart-logistics/commit/921d66ba7b5c2b7639b7eca77702baec4da2014c)
passou em 46 testes, incluindo coexistência com a expansão, recuperação e rollback
que recusa histórico não legado. `alembic check` passou nos dois heads. O [procedimento de
transição](04-transicao-g05c.md) cobre a ponte expand/contract, a alternativa de
janela controlada e a recuperação. A evidência do backup do projeto Neon e a
autorização final continuam pendentes. As branches avançaram para `4baa52de`
(expansão) e `95ce86cf` (contração) com uma alteração de formatação nos testes
históricos. Ruff e `ruff format --check` passaram nos dois heads.
Uma rodada adicional em cada head aprovou os 48 testes de fundação
organizacional e recuperação da otimização.

`CONFIRMADO`: G06-A ([#487](https://github.com/RennaN-C/loadx-smart-logistics/issues/487))
está na [branch remota](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g06a-distributions)
em `73a6d15d`, após 119 testes de integração e 51 unitários locais. Sua
integração depende de G05-C. G06-B ([#488](https://github.com/RennaN-C/loadx-smart-logistics/issues/488))
está na [branch remota](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g06b-loading)
em `817d13d5`, com a migration `20261125_0047` da pilha original, escopo por organização
nas sessões e itens e FKs que exigem o mesmo plano. Duas rodadas direcionadas
no PostgreSQL 16 passaram com 98 e 71 testes. Ruff e 38 unitários direcionados
passaram. A suíte unitária completa em Linux/Python 3.12 passou com 1.762 testes
e o `alembic check` confirmou `0047`. A suíte unitária ampla em Windows
apresentou falhas também reproduzidas em `73a6d15d`.
As branches adaptadas [G06-A `772351b9`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g06a-after-contract)
e [G06-B `9ef1f9f2`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g06b-after-contract)
descendem de `921d66ba` com revisões `20261126_0047` e `20261126_0048`.
Passaram 95 testes em G06-A e 241 na suíte ampliada de G06-B. Os SHAs originais
continuam disponíveis para comparação.

`CONFIRMADO`: [G07-A `cefcac3a`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g07a-trips)
aplica `20261126_0049` sobre G06-B para persistir a organização das viagens e
filtrar leituras relacionadas. Passaram 1.765 testes unitários Linux e 54 de
integração PostgreSQL 16 na pilha adaptada. O isolamento persistente de
entregas, cancelamentos e interrupções é a fatia seguinte.

`CONFIRMADO`: [G08-A `0f7d6086`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g08a-occurrence-reads)
filtra consultas por UUID, listagens, totais e referências de ocorrências pela
organização da viagem. Na pilha adaptada, passaram 10 testes PostgreSQL 16 e
37 unitários direcionados, além de Ruff. O recorte usa o schema de G07-A. A persistência de
ownership em ocorrências, histórico e evidências continua nas próximas fatias.
O verificador offline de G09 ([#489](https://github.com/RennaN-C/loadx-smart-logistics/issues/489))
está em revisão na [PR #490](https://github.com/RennaN-C/loadx-smart-logistics/pull/490).
Seu SHA `0c4733db` traz a fixture de vigência relativa. 47 testes de autenticação
e 26 do verificador passaram localmente. A [CI #1311](https://github.com/RennaN-C/loadx-smart-logistics/actions/runs/45742147770)
aprovou 3.364 testes no backend e os jobs de frontend e segurança. Também passaram o
[contrato](https://github.com/RennaN-C/loadx-smart-logistics/actions/runs/45742147765)
e [SonarCloud](https://sonarcloud.io/dashboard?id=RennaN-C_loadx-smart-logistics&pullRequest=490).
A preparação do contrato de identidade, permissões e
núcleo comercial (#440/#441) foi registrada no commit local `2c2e8435`, com
cenários de aceite para troca, grant de proprietário e vencimento. Nenhum
contrato comercial foi ativado.

`CONFIRMADO`: [identidade contextual `1c0ade02`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/identity-context-resolution)
resolve papel, perfil e motorista no contexto validado da sessão. A suíte local
passou em 295 casos. O [bootstrap `f39ed297`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/platform-owner-bootstrap)
de `PLATFORM_OWNER` exige execução administrativa fora de HTTP, usuário ativo
com MFA e referências de aprovação. Passaram 28 testes específicos e 67 de
regressão. Nenhuma concessão foi executada fora dos testes.

`CONFIRMADO`: [G10 `7cdf3e12`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g10-outbox-admission)
exige contexto legado na API administrativa da outbox. Em 60 testes PostgreSQL
16, passaram também a recuperação em processos separados e as regressões de
OpenAPI. [G11 `1c1fdb37`](https://github.com/RennaN-C/loadx-smart-logistics/tree/feat/tenancy-g11-import-admission)
condiciona importações e seu histórico ao contexto legado validado e vincula
comandos externos à organização configurada no emissor autenticado. Passaram 82
casos de importação, CSV e OpenAPI e 90 de comandos e webhook. O isolamento
persistente desses dois grupos depende dos schemas anteriores.

### Contratos que liberam os próximos recortes

| Recorte | Fronteira a validar antes da migration | Regressão usada como base |
| --- | --- | --- |
| G07 | Viagem deriva organização do plano e confere o motorista. Entrega confere viagem, pedido e parte. Cancelamento e interrupção preservam o histórico quando a mesma chave é repetida em duas organizações. | `test_oc94_trip_interruption.py`, `test_oc94_cancellation_execution.py` |
| G08 | Timeline valida o alvo polimórfico antes de montar a resposta. Evidências conferem a mesma entrega e o evento de histórico, com autor e revogador validados. | `test_occurrences_api.py`, `test_delivery_evidences.py` |
| G09 | Conferir export completo à parte do verificador. Preservar a origem de eventos derivados e o objeto do anexo sem confiar em ownership inferido pelo ator. | `test_operational_attachments.py` e [reconciliação sintética](https://github.com/RennaN-C/loadx-smart-logistics/pull/490) |
| G10 | Preservar idempotência da entrega e retries da outbox sob tenant validado. A categoria SECURITY continua global, e destinatário e recurso operacional precisam pertencer à mesma organização. | `test_notification_inbox.py`, `test_outbox.py` |
| G11 | Resolver organização pela integração autenticada ou pela sessão da importação. A mesma chave externa em organizações distintas deve resultar em operações independentes. Validar referências dos registros importados e preservar rollback do lote. | `test_external_commands.py`, `test_registration_imports.py` |

`CONFIRMADO`: na base `2bef6071` com a preparação offline de G09, as regressões
acima registraram 205 testes aprovados no Windows. Um caso com payload grande
teve erros de setup e teardown pelo limite de 32.767 caracteres de variável de
ambiente. Os quatro casos de conteúdo inválido de anexo passaram na repetição
em Linux/Python 3.12 com PostgreSQL 16. Isso é uma linha de base anterior à
migração de G07–G11.

`RISCO IDENTIFICADO` para G10: `OutboxRepository.stage` grava a chave estável
do evento, usada no envelope entregue pelo worker. A migração não deve regenerar
chaves já encaminhadas ao adaptador. O contrato contextual para eventos novos
precisa preservar a deduplicação durante retries e respeitar o tamanho do
campo `outbox_events.idempotency_key`. Exercitar replay durante a transição das
versões do worker e término de leases antes de aprovar o encadeamento.

`CONFIRMADO`: a pilha candidata usa `20261115_0044` → `20261126_0045` (expansão)
→ `20261126_0046` (contração). G06-A/B passam às revisões candidatas
`20261126_0047` e `20261126_0048`. A expansão é o único head candidato do primeiro
deploy. A contração só é aplicável após comprovar a retirada dos processos antigos.

`CONFIRMADO`: a Issue #476 identifica que `optimization_requests.distribution_id`
depende de `load_distributions`, pertencente a G06. A mudança segue expansão,
chave/consultas/locks contextuais e, após G06, FK composta definitiva. Não apagar
resultados históricos nem afirmar isolamento completo pela presença da coluna.
O aceite local exige PostgreSQL 16 com backfill, contagens, replay A/B com mesmo
ator/chave, UUID conhecido, concorrência, rollback e downgrade seguro, além de
Ruff e regressões de recuperação. A conclusão depende dos resultados executados,
da revisão e dos checks da PR no SHA final.

`RISCO IDENTIFICADO`: aplicar a migration original da PR #486 em um único deploy
rompe a escrita da versão anterior. A ponte temporária da candidata usa conexão
PostgreSQL direta para preservar o advisory lock até o commit. As operações
longas e sem chave devem entrar na contagem de drenagem por instância se o
ensaio operacional indicar necessidade de janela.

`CONFIRMADO`: G06 depende da integridade adiada de distribuição (`0015`), da
proteção de planos em operação e da reconciliação após cancelamentos (`0028` e
`0034`). A preparação de G06 precisa preservar esses triggers e identificar o
tenant do checklist pelo plano da sessão e do item. Além dos repositórios donos,
revisar referências em frota, agenda, entregas e relatórios do Loxi. A FK composta
de recuperação entra quando `load_distributions` tiver ownership comprovado.

`RISCO IDENTIFICADO`: na base auditada, diagnósticos assinados do Loxi estão
vinculados ao ator e ao tempo, sem organização; a identidade usada para limpar
a conversa no frontend contém usuário/papel/permissões, sem organização.
Esses caminhos precisam de vínculo contextual e testes antes da troca de empresa.
Os benchmarks existentes também não comprovam orçamento de concorrência HTTP
nem autorizam elevar o limite público de volumes.

`DECISÃO NECESSÁRIA`: escolher o gateway após avaliação comercial e Sandbox.
Até lá, avançar contratos e simulações independentes do provedor. Segunda
organização operacional, migrations remotas, merge com impacto no auto-deploy,
release comercial e cobranças reais continuam sujeitos aos gates e às
autorizações explícitas aplicáveis. RLS permanece defesa adicional a avaliar,
sem substituir filtros e integridade contextual na aplicação.
