# Autenticação

Login, hash de senha, token e autorização por perfil. Não cadastra regras específicas dos demais módulos.

## Estrutura

- `models.py`: sessões opacas e throttling durável de login.
- `schemas.py`: contrato Pydantic `AuthLogin`.
- `repository.py`: persistência de sessões e contadores de login.
- `sessions.py`: emissão, resolução, expiração, CSRF e revogação de sessões.
- `dependencies.py`: sessão autenticada, CSRF e verificação de papéis.
- `bootstrap.py`: comando interativo para criar o primeiro `ADMIN`.
- `service.py`: bootstrap e autenticação.
- `router.py`: endpoints HTTP.
- `domain/`: objetos e regras puras, quando necessário.

Crie somente os arquivos necessários para a ocorrência atual.

## Endpoints

- `POST /api/v1/auth/login`: valida e-mail/senha, cria sessão e retorna o usuário.
- `GET /api/v1/auth/me`: restaura o usuário pelo cookie de sessão.
- `POST /api/v1/auth/logout`: revoga a sessão atual e remove o cookie.

`CONFIRMADO`: `D03` e `ADR-004` removeram `POST /api/v1/auth/register` do contrato. O primeiro `ADMIN` usa bootstrap local e os usuários seguintes são criados por `ADMIN` em `/api/v1/users`.

`CONFIRMADO`: a `OC51-D` removeu `/auth/register` também do código e do OpenAPI.

## Regras implementadas

- Senha nunca é retornada pela API.
- Senha é persistida somente como `password_hash`.
- Sessão usa identificador opaco de 256 bits e persiste somente seu SHA-256.
- Produção usa `__Host-loadx_session` com `HttpOnly`, `Secure`, `SameSite=Lax`,
  `Path=/` e sem `Domain`; local HTTP usa `loadx_session` sem `Secure`.
- Sessões expiram após 30 minutos inativas ou 8 horas absolutas.
- Métodos inseguros exigem origem exata e `X-CSRF-Token` quando autenticados.
- Login de usuário inativo é bloqueado.
- Login não diferencia publicamente e-mail inexistente, senha inválida ou usuário
  inativo.
- Falhas de login são limitadas por conta e IP com HMAC dos identificadores,
  bloqueios progressivos de 1, 5, 15 e 60 minutos e `Retry-After`.
- Uma autenticação válida remove os contadores correspondentes; não existe
  bloqueio permanente automático.
- Login, falha, criação, expiração e revogação de sessão emitem eventos JSON no
  logger `loadx.security`. Falhas contra papel crítico ou com atraso de
  throttling usam `alert=true`; os eventos não aceitam e-mail, IP bruto, senha,
  segredo, documento ou token.
- `/auth/me` rejeita sessão ausente, inválida, revogada, expirada ou de usuário
  inexistente.
- O OpenAPI documenta o esquema cookie `SessionCookie`.
- Papéis inválidos na configuração da autorização são rejeitados e acesso sem papel permitido usa `AUTH_FORBIDDEN`.
- O bootstrap fixa `role = ADMIN` e `active = true`, lê a senha de forma oculta e recusa execução quando já existe qualquer usuário.

## Pendências

- `CONFIRMADO`: a matriz de permissões e a negação por padrão seguem `docs/04-regras-negocio.md` e `ADR-004`; a `OC51-I` auditou todos os endpoints de negócio implementados.
- `CONFIRMADO`: D18 e `ADR-020` eliminaram JWT/refresh token para o frontend
  próprio e definiram sessões opacas revogáveis.


## Minha conta — OC92

`CONFIRMADO`: todos os perfis autenticados podem consultar `/auth/me` e usar os contratos próprios abaixo. O ator sempre vem da sessão; não existe parâmetro de usuário alvo.

| Método e caminho (prefixo `/api/v1`) | Contrato |
|---|---|
| `PATCH /auth/me` | Nome e e-mail obrigatórios, normalizados; somente esses dois campos são aceitos. Retorna `UserRead`, sem credenciais. |
| `POST /auth/me/password` | `current_password`, `new_password`; política central de 15–128 caracteres/Unicode/blocklist. Sucesso 204, revoga **todas** as sessões, inclusive atual, e remove cookie. Novo login obrigatório. |
| `GET /auth/me/sessions` | Array das sessões próprias não revogadas e não expiradas. UUID, `current`, `created_at`, `last_seen_at`, `idle_expires_at`, `absolute_expires_at`; sem token/hash, IP ou user agent. |
| `DELETE /auth/me/sessions/{session_id}` | 204 para sessão própria (idempotente enquanto autenticado); 404 indistinguível para UUID inexistente ou de outro usuário. Remove cookie se a atual for revogada. |
| `POST /auth/me/sessions/revoke-others` | 204; revoga as demais sessões e mantém a atual. |

`CONFIRMADO`: campos extras como role/active/password/driver_id em edição pessoal retornam 422; e-mail duplicado retorna 409. Senha atual incorreta retorna 400 `AUTH_CURRENT_PASSWORD_INVALID`, sem revogar a sessão. Falhas de confirmação usam o throttling durável existente por conta/IP, com 429/Retry-After quando bloqueado. Validar a política da nova senha não emite sessão ou modifica dados.

`CONFIRMADO`: métodos inseguros preservam Origin e CSRF centrais; ausência/expiração/revogação usam 401 e usuário inativo 403. Alterações pessoais reutilizam `UserService`, unicidade PostgreSQL e auditoria `USER_UPDATED` com nomes dos campos, sem valores. Eventos `AUTH_OWN_PROFILE_UPDATED`, `AUTH_OWN_PASSWORD_CHANGED`, `AUTH_OWN_PASSWORD_REJECTED` e revogação usam somente UUIDs/metadados seguros.

`CONFIRMADO`: mutações bloqueiam usuário antes de sessões e revalidam a sessão sob lock. Consulta autenticada segue a mesma ordem para evitar deadlocks. Troca de hash, revogação e auditoria compartilham commit/rollback. A emissão ao final do login compara o hash verificado com o atual sob lock de usuário, impedindo criar uma sessão com credenciais invalidadas por troca concorrente. Nenhuma migration: `users`, `auth_sessions` e `audit_events` atuais suportam o contrato; head `20261009_0023`.

`CONFIRMADO`: frontend restaura os dados por `/auth/me` após F5; lista sessões pela API, oferece confirmação e reconsulta após revogação. Não grava dados de sessão em Web Storage nem inventa dispositivos/localização. Conta é separada de configurações administrativas e logísticas. Password/sessions ficam concentrados no módulo auth e nos adapters da feature de conta, para futura delegação central, sem SSO, MFA, recuperação ou administração de terceiros nesta OC.

## OC98 — recuperação de senha e MFA

`CONFIRMADO`: ADR-038 complementa ADR-020. Login de ADMIN/LOGISTICS_MANAGER (ou
conta com MFA voluntário) retorna `MfaChallengeRead` em vez de `UserRead`:
`challenge_token`, `purpose=ENROLL|LOGIN`, `expires_at`. Nenhum cookie autenticado
é emitido antes de `POST /auth/mfa/verify`. Login CHECKER/DRIVER sem MFA preserva
UserRead/cookie/CSRF. Consumidores devem discriminar pela presença de
`challenge_token`; frontend mantém a credencial intermediária somente em memória.

| Método/caminho | Entrada / retorno |
|---|---|
| POST /auth/password-recovery | email / 202 neutro; 503 se infraestrutura ausente para qualquer conta |
| POST /auth/password-recovery/confirm | token, new_password / 204, encerra todas as sessões, sem login automático |
| POST /auth/mfa/setup | challenge_token ENROLL / provisioning_uri, somente configuração autorizada |
| POST /auth/mfa/verify | challenge_token, code (TOTP ou recuperação em LOGIN) / user, recovery_codes; cookie/CSRF normal somente após validação |
| GET /auth/me/mfa | sessão própria / enabled, required; nunca segredo ou códigos |
| POST /auth/me/mfa/enroll | password / desafio ENROLL, revoga sessões anteriores; somente conta ainda sem MFA |
| POST /auth/me/mfa/recovery-codes | password, code / códigos novos, anteriores invalidados |
| POST /auth/me/mfa/disable | password, code / 204, revoga todas as sessões; perfil sensível exige novo cadastro no login |

Todos os caminhos usam `/api/v1`. Endpoints intermediários exigem Origin e
credencial restrita; os de conta preservam também cookie/CSRF e ownership. 400
indica verificação inválida/expirada, 429 orçamento durável excedido, 503 chave
ou infraestrutura indisponível. Schemas extras são proibidos. Edição de e-mail
em conta com MFA exige `current_password` + `second_factor`, invalida links
pendentes e consome segundo fator na transação da edição. ADMIN não possui
reset de MFA de terceiros.

Tokens usam SHA-256 e alta entropia; códigos TOTP não são persistidos. Segredo
TOTP é cifrado com Fernet; `cryptography` é a única dependência nova, justificada
pela criptografia autenticada. RFC 6238 testada com vetores oficiais. A mesma
ordem de locks de OC92 serializa consumo/replay/revogação. Falha de auditoria
reverte hash, token, fator e sessão. Migration 20261021_0029 sucede 20261020_0028 (OC90) e revoga
sessões sensíveis anteriores; downgrade bloqueia dados OC98, sem apagá-los.

### Configuração de produção

- MFA_ENCRYPTION_KEY: chave Fernet independente, via cofre/secrets; nunca usar
  SECRET_KEY nem chave de teste. Provisionar antes de aplicar OC98.
- PASSWORD_RECOVERY_PROVIDER=smtp, PASSWORD_RECOVERY_URL=https://dominio-aprovado/password-reset.
- SMTP_HOST, SMTP_PORT (465 por padrão), SMTP_USERNAME, SMTP_PASSWORD e SMTP_SENDER.
- SMTP usa TLS verificado, autenticação e timeout de cinco segundos. Link usa
  fragmento; o frontend o remove do histórico imediatamente após montagem.
- Sem configuração, falha fechada e não afirma entrega. 202 aceita solicitação,
  não comprova recebimento SMTP. BackgroundTasks separa entrega da resposta;
  falha emite somente evento seguro; queda do processo exige reenvio. Não há
  promessa de fila durável ou SLA de e-mail nesta OC.
- Sincronização UTC/NTP, backup/restauração da chave, retenção dos eventos e
  recuperação assistida com duplo controle são responsabilidades operacionais.

`RISCO IDENTIFICADO`: não trocar/perder MFA_ENCRYPTION_KEY sem recriptografar
segredos existentes. Sem dispositivo e códigos, acesso permanece bloqueado;
contingência assistida não possui endpoint de bypass. SMTP real requer
infraestrutura aprovada e não é acionado por testes/fake de navegador.

`CONFIRMADO`: revisão de concorrência revalida o estado MFA/papel no próprio gate
sob lock de conta/fator antes de emitir sessão por senha e conserva o hash
verificado mesmo após commit/expiração ORM. Promoção de perfil, ativação do fator
ou troca de senha concorrentes abortam esse login. Ativação invalida sessões por
senha criadas durante cadastro voluntário. Consumo de código de recuperação é
registrado somente depois do commit, inclusive na edição de e-mail. Limites de
login só são limpos após comprovar o segundo fator. Testes específicos cobrem
essas janelas e a ausência de evento de consumo em rollback.

### Complemento OC98 — QR local e transporte de e-mail

`CONFIRMADO`: na etapa de cadastro, **Preparar autenticador** obtém uma única
URI por montagem/desafio. `qrcode.react` (MIT, versão fixada no lockfile) gera
SVG local e escaneável, com margem branca em ambos os temas, sem chamadas a
serviços externos. O segredo não muda em rerender. A alternativa expansível
permite selecionar/copiar a chave Base32 e consultar a URI. Bloqueio da área
de transferência mantém a cópia manual. O desafio expira pelo relógio informado
pelo servidor; a interface remove o QR/chave e orienta novo login. A validação
servidora continua sendo a autoridade (cinco minutos, antirreplay e throttling).
Não publicar capturas de QR/chave/códigos reais em tickets ou logs.

`CONFIRMADO`: produção usa `PASSWORD_RECOVERY_PROVIDER=smtp`,
`PASSWORD_RECOVERY_URL=https://dominio-aprovado/password-reset`, `SMTP_HOST`,
`SMTP_SENDER`, `SMTP_USERNAME` e `SMTP_PASSWORD` (cofre/ambiente, nunca git).
Escolher explicitamente:

- `SMTP_SECURITY=ssl`, `SMTP_PORT=465`: TLS desde a conexão (padrão).
- `SMTP_SECURITY=starttls`, `SMTP_PORT=587`: EHLO, STARTTLS obrigatório, novo
  EHLO, autenticação e envio. Falta/falha de STARTTLS aborta, sem fallback.

Ambos verificam certificado/hostname, usam TLS mínimo 1.2 e timeout de cinco
segundos. Erros SMTP/timeout emitem somente evento sanitizado, sem destinatário,
credenciais, token ou resposta do servidor. 202 significa solicitação aceita,
não entrega comprovada. Configuração ausente/inválida gera 503 neutro antes da
consulta de conta. Tokens continuam com quinze minutos, uso único e substituição;
reset revoga sessões e preserva MFA/permissões OC112.

#### Caixa de entrada local opcional (sem serviço externo)

`CONFIRMADO`: execute na raiz, sem reiniciar ou migrar o restante do ambiente:

```sh
docker compose -f compose.mailpit.yaml --profile mail up -d
```

A interface fica em `http://localhost:8025`; SMTP em `127.0.0.1:1025`.
O profile não publica portas fora do loopback e não possui volume de mensagens.
Use **somente dados fictícios**. O Mailpit armazena links de acesso: não exponha
sua interface em túnel público. Para parar apenas esse serviço:

```sh
docker compose -f compose.mailpit.yaml --profile mail stop mailpit
```

Configure estas variáveis no processo local do backend (não é necessário
alterar `.env` existente nem a chave MFA):

```text
APP_ENV=local
PASSWORD_RECOVERY_PROVIDER=smtp
PASSWORD_RECOVERY_URL=http://localhost:5173/password-reset
SMTP_SECURITY=local
SMTP_HOST=127.0.0.1
SMTP_PORT=1025
SMTP_SENDER=loadx@example.test
SMTP_USERNAME=
SMTP_PASSWORD=
```

`CONFIRMADO`: esse remetente `.test` é exclusivamente fictício para Mailpit,
não uma credencial funcional de produção. Backend dentro do Compose pode usar
`SMTP_HOST=mailpit` se ambos os arquivos Compose compartilharem a mesma rede;
backend no host usa loopback. Transporte sem TLS/autenticação é aceito apenas
com `APP_ENV=local`, host exato `localhost`, `127.0.0.1`, `::1` ou `mailpit` e
sem credenciais. HTTP só aceita a URL exata acima: outra porta, host, caminho,
query, fragmento ou credenciais são rejeitados. Produção exige HTTPS e transporte
TLS autenticado. `MFA_ENCRYPTION_KEY` atual deve permanecer intacta.

Teste manual: solicite **Esqueceu sua senha?**, abra o e-mail no Mailpit e o
link em navegador na mesma máquina/origem `localhost:5173`; redefina a senha.
Verifique que o fragmento desaparece, link repetido é recusado, sessão anterior
é encerrada e a nova senha ainda exige MFA. Solicitar outro link invalida o
anterior. Fluxo sem usuário elegível mantém a mesma resposta, sem e-mail.
`RISCO IDENTIFICADO`: Mailpit não comprova entrega externa, reputação de domínio,
SPF/DKIM/DMARC ou TLS do provedor. Validar produção separadamente com configuração
aprovada. Não há fila durável/reenvio automático nesta OC.

### Dispositivos confiáveis — Issue #222

`CONFIRMADO`: ADR-038 define confiança opcional por 30 dias sem prolongar sessão.
Aplicar migration `20261021_0030` (anterior `20261021_0029`) e configurar
`TRUSTED_DEVICES_ENABLED=true` por padrão no código e no `.env.example`;
`TRUSTED_DEVICE_DAYS=30`, aceitos 1–30. A caixa de confiança segue desmarcada
por padrão e só é exibida no login com TOTP após o cadastro obrigatório.
O usuário precisa confirmar o código e escolher confiar no navegador.
Ambientes específicos podem definir `TRUSTED_DEVICES_ENABLED=false` para desligar
o recurso, inclusive durante homologação; uma variável já definida prevalece
sobre o valor padrão do projeto. Não alterar chave MFA existente.

- `MfaChallengeRead` adiciona `trusted_device_days` (null quando indisponível ou
  ENROLL); clientes antigos continuam compatíveis.
- `POST /auth/mfa/verify` aceita `trust_device: boolean=false` estrito. Somente
  LOGIN + TOTP + opt-in + flag habilitada cria cookie; ENROLL/recuperação ignoram
  opt-in. JSON de resposta continua sem token de dispositivo.
- Cookie `__Host-loadx_trusted_device` em produção, `loadx_trusted_device` local;
  HttpOnly, SameSite=Lax, Path=/, sem Domain e Secure em produção, Max-Age/Expires
  absoluto de até 30 dias. Nenhum segredo em Web Storage, URLs ou logs.
- `POST /auth/login` primeiro valida senha/throttling. Cookie válido somente
  dispensa TOTP; sem validade, devolve desafio normal. Continua UserRead/cookie
  da sessão de 8h com idle de 30min. Não autentica diretamente pelo dispositivo.

| Método/caminho em `/api/v1/auth/me/trusted-devices` | Retorno |
|---|---|
| GET vazio | enabled, lifetime_days, items com id/created_at/last_used_at/expires_at/current |
| DELETE /current | 204, esquece o navegador próprio e limpa cookie |
| DELETE /{device_id} | 204 idempotente, UUID alheio/inexistente não revela existência; limpa cookie se correspondente |
| POST /revoke-all | 204 idempotente, revoga confiança da conta e limpa cookie |

Sessão própria exige autenticação e mutações exigem Origin/CSRF, para todos os
perfis, inclusive CUSTOM. Não concede permissão de gestão de terceiros. Erros
seguem envelope existente (401/403/422; storage indisponível 503 sanitizado).
Datas UTC e listagem determinística; máximo vinte dispositivos ativos. Não
retorna hash, vínculo de segurança, IP, User-Agent ou token. Apenas credenciais
vigentes e compatíveis com conta/fator aparecem; revogadas permanecem no banco.

`CONFIRMADO`: Meu perfil → Segurança lista dados reais e permite esquecer,
remover e revogar todos com confirmação. A sessão atual permanece ativa.
Alterações de segurança revogam confiança na mesma transação, incluindo
permissões CUSTOM, reset/troca de senha, conta inativa e códigos regenerados.
Criação/uso/remoção têm auditoria; detalhes e limites estão na ADR-038.

Roteiro manual: cadastrar autenticador (sem checkbox) → sair → autenticar por
senha + TOTP marcando confiança → sair → entrar só com senha → repetir após
expiração da sessão → confirmar exigência de MFA em outro navegador → esquecer
no perfil → sair → confirmar MFA obrigatório novamente. Código de recuperação
com opt-in não cria cookie. Trocar senha/fator ou revogar confiança invalida
imediatamente o bypass; operações sensíveis ainda pedem fator real.
`RISCO IDENTIFICADO`: habilitar flags/deploy e teste manual final permanecem
fora desta entrega. Nunca confiar em navegador público/compartilhado.


## Contexto organizacional — fase 1 da v1.4.0

`auth_sessions.active_organization_id` é `NOT NULL` e preenchido no servidor
a partir de membership ativa. A migration valida o backfill antes de aplicar a
restrição no PostgreSQL. A sessão é recusada se a membership for
suspensa/removida ou a organização deixar de estar ativa. O cliente não pode
enviar o contexto por header ou payload.

`CONFIRMADO` (#448): o contexto é obrigatório e limitado à organização legada
nesta fase. Sessões sem contexto ou com outra organização são revogadas na
resolução; contas sem membership legada ativa não recebem nova sessão.

O produto continua single-tenant. Habilitar outra empresa depende de
`organization_id`, FKs compostas, filtros explícitos e testes de isolamento
em todos os módulos.

## Contexto organizacional interno

`CONFIRMADO`: emissão e resolução usam `OrganizationContextService` do módulo de
organizações. A resolução anexa `ResolvedOrganizationContext` imutável ao objeto
interno `ResolvedAuthSession`, com os dados atuais da membership persistida.
Contexto inexistente, membership/organização inativa ou organização não legada
mantêm as recusas e revogações de sessão existentes. O contexto de cada
requisição vem da sessão persistida. O UUID enviado à rota de troca passa pela
validação das opções elegíveis antes da nova emissão.

`CONFIRMADO` (#441): emissão e resolução exigem correspondência entre papel,
perfil e motorista da membership validada e os campos de compatibilidade de
`User` ainda consumidos por serviços legados. Divergência recusa a emissão e
revoga a sessão apresentada. A dependência HTTP escolhe a resolução de perfil
personalizado pelo papel da membership, relê o perfil sob os locks existentes
e valida a identidade devolvida antes de entregar o ator à rota. Os DTOs,
cookies e requisitos de MFA seguem o contrato vigente.

`CONFIRMADO` (#441): `AuthSessionService.replace_organization_context` é a
operação interna para substituir a sessão. Exige o token e o CSRF atuais, relê
o estado do usuário e da membership, e grava a revogação anterior junto à nova
emissão. A substituição gera outro token/CSRF, conserva o vencimento absoluto
original e afeta somente a sessão apresentada. Duas chamadas concorrentes para
o mesmo token anterior admitem uma única substituição.

`GET /auth/organizations` informa o contexto ativo e as opções elegíveis da
conta. `POST /auth/organizations/switch` aplica a operação de substituição e
devolve o token CSRF e o cookie da nova sessão. O resolver permite apenas a
empresa legada nesta etapa. Destino desconhecido ou não habilitado recebe
`AUTH_ORGANIZATION_UNAVAILABLE` e a sessão anterior continua válida. A
liberação da segunda empresa depende dos gates da ADR-049.
