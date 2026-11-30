# Administração global

CONFIRMADO nesta candidata: `/platform` utiliza cookie próprio, senha e MFA a cada login, valida o singleton, fator, senha, expiração e inatividade em cada requisição. Não concede sessão logística. ADMIN local não acessa auditoria geral, saúde global ou fila técnica; históricos contextuais continuam nas rotas operacionais.

Cadastro: criar empresa pendente → emitir convite → entregar o link por canal verificado ao destinatário → aceitar com senha e MFA da identidade existente, quando habilitado → ativar explicitamente para testes. Solicitações públicas começam sem verificação; o proprietário emite link de verificação para entrega pelo canal de contato antes de aprovar. Links são apresentados uma única vez, expiram em 24 horas e persistem apenas como hash. Nunca cole links em issues, logs ou repositórios.

Ativação manual requer `PLATFORM_TEST_MODE=true`, administrador ativo e prazo de 1–30 dias. O prazo é verificado na resolução do contexto e não representa licença comercial. Não há cobrança ou assinatura nesta etapa.

Diagnósticos globais expõem somente indicadores e metadados técnicos. Retry de fila exige solicitação do proprietário, aprovação independente de ADMIN ativo da empresa, validade de até 60 minutos e uso único. A aprovação pode ser revogada; o executor revalida o aprovador e a organização. O serviço existente grava o ADMIN delegante na trilha operacional e o proprietário real na auditoria global, atomicamente. Nenhum endpoint global retorna payload, arquivo ou documento do tenant.

Bootstrap: reaproveita PR #500, fora de HTTP, UUID exato de identidade existente, ativa, com MFA, lock singleton e logs protegidos. Comando: `python -m app.modules.organizations.platform_owner_bootstrap --user-id UUID --reason MOTIVO --operator-reference OPERADOR --approval-reference APROVACAO`. Confirmar o destino configurado e a titularidade fora de banda; preservar logs de segurança da operação. Não há force, promoção por UI ou transferência. Esta implementação não executa a concessão real.
