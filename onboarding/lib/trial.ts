// Quem pode converter o teste em assinatura: plano 'trial' ainda válido ('ativo') ou já
// vencido e suspenso pelo scheduler ('suspenso'). Qualquer outro plano/status (pagante,
// cancelado, cadastro pendente) segue o fluxo normal do /assinar.
export const CONVERTIBLE_STATUSES = ["ativo", "suspenso"];

export function isConvertibleTrial(tenant: { plano: string; status: string }): boolean {
  return tenant.plano === "trial" && CONVERTIBLE_STATUSES.includes(tenant.status);
}
