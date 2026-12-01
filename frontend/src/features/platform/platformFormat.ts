const labels: Record<string, string> = {
  ACTIVE: "Ativo", SUSPENDED: "Suspenso", PENDING: "Pendente", CANCELED: "Cancelado",
  REMOVED: "Removido", UNVERIFIED: "Aguardando confirmação", APPROVED: "Aprovado",
  REJECTED: "Recusado", REQUESTED: "Aguardando autorização", REVOKED: "Revogado",
  CONSUMED: "Utilizado", RETRYABLE: "Aguardando nova tentativa", TERMINAL: "Falha definitiva",
  UNCERTAIN: "Resultado incerto", PROCESSING: "Em processamento", SENT: "Enviado",
  SUCCEEDED: "Concluído", DELIVERED: "Entregue", FAILED: "Falhou", DISPATCHING: "Em envio", QUEUED: "Na fila",
  EXPIRED: "Expirado", ADMIN: "Administrador", LOGISTICS_MANAGER: "Gestor de logística",
  CHECKER: "Conferente", DRIVER: "Motorista", CUSTOM: "Perfil personalizado",
  ORGANIZATION_CREATED: "Empresa cadastrada", ORGANIZATION_UPDATED: "Empresa editada",
  ORGANIZATION_ACTIVE: "Empresa ativada", ORGANIZATION_SUSPENDED: "Empresa suspensa",
  INVITATION_CREATED: "Convite emitido", INVITATION_REVOKED: "Convite revogado",
  INVITATION_ACCEPTED: "Convite aceito", MEMBERSHIP_UPDATED: "Vínculo atualizado",
  CONTACT_VERIFIED: "Contato confirmado", CONTACT_VERIFICATION_ISSUED: "Link de confirmação emitido",
  REGISTRATION_APPROVED: "Solicitação aprovada", REGISTRATION_REJECTED: "Solicitação recusada",
  PLATFORM_SETTINGS_UPDATED: "Configurações atualizadas", PLATFORM_QUEUE_VIEWED: "Fila consultada",
  PLATFORM_HEALTH_VIEWED: "Diagnóstico consultado", PLATFORM_LOGIN: "Acesso administrativo",
  PLATFORM_LOGOUT: "Sessão encerrada", SUPPORT_REQUESTED: "Suporte solicitado",
  SUPPORT_APPROVED: "Suporte autorizado", SUPPORT_REVOKED: "Autorização revogada",
  SUPPORT_OUTBOX_RETRIED: "Evento reprocessado",
  healthy: "Disponível", ok: "Disponível", operational: "Operacional", ready: "Disponível",
  available: "Disponível", partial: "Disponibilidade parcial", limited: "Limitado",
  timeout: "Tempo de resposta excedido", not_implemented: "Indisponível",
  internal: "Interno", api: "Serviço LoadX", webhook: "Recebimento de notificações", notifications: "Notificações",
  degraded: "Instável", unavailable: "Indisponível", disabled: "Desativado",
  unconfigured: "Não configurado", not_configured: "Não configurado", error: "Falha",
  active: "Ativo", configured: "Configurado", database: "Banco de dados",
  storage: "Armazenamento", worker: "Processamento em segundo plano", whatsapp: "WhatsApp",
  ai: "Assistente Loxi", integrations: "Integrações", outbox: "Fila de processamento",
  local: "Local", external: "Externo", mock: "Simulado", real: "Real", simulated: "Simulado",
};

const diagnostics: Record<string, string> = {
  WORKER_NOT_OBSERVED: "Processamento em segundo plano ainda não verificado.",
  READINESS_FAILED: "O serviço não passou na verificação.",
  TIMEOUT: "O serviço demorou para responder.",
  PROVIDER_NOT_IMPLEMENTED: "A integração ainda não está disponível.",
  APPROVAL_REQUIRED: "A integração aguarda aprovação.",
  PROVIDER_FAILED: "O serviço integrado retornou uma falha.",
  INVALID_SIGNAL: "O serviço integrado retornou um resultado inválido.",
  NO_RECIPIENT: "Sem destinatário.",
  TRANSIENT: "Falha temporária.",
  PERMANENT: "Falha permanente.",
  TIMEOUT_UNKNOWN: "Sem confirmação dentro do prazo.",
  UNKNOWN_RESULT: "Resultado ainda não confirmado.",
  LEGACY_FAILED: "Falha registrada anteriormente.",
  LEGACY_UNKNOWN: "Resultado anterior sem confirmação.",
};

export const diagnostic = (code: string): string | undefined => diagnostics[code];

export const label = (value: string, fallback = "Outro") => labels[value] ?? labels[value.toLowerCase()] ?? fallback;
export const date = (value: string | null) => value ? new Date(value).toLocaleString("pt-BR") : "—";
