// Validação do formulário público de interessados (/teste). Sem dependências, para testar offline.

export const N_CLIENTES = ["1-10", "11-30", "31-60", "60+"] as const;

export type LeadInput = {
  nome: string;
  national: string; // DDD + número, sem 55
  cidade: string | null;
  nClientes: string | null;
  origem: string | null;
};

/** Devolve o lead normalizado ou a mensagem de erro para mostrar ao visitante. */
export function parseLead(body: unknown): LeadInput | { error: string } {
  const b = (body ?? {}) as Record<string, unknown>;
  const text = (v: unknown, max: number) => (typeof v === "string" ? v.trim().slice(0, max) : "");

  const nome = text(b.nome, 120);
  if (nome.length < 2) return { error: "Informe seu nome." };

  const digits = text(b.telefone, 30).replace(/\D/g, "");
  const national = digits.startsWith("55") && digits.length >= 12 ? digits.slice(2) : digits;
  // DDD (11–99) + 8 ou 9 dígitos; celular começa com 9 quando tem 9 dígitos.
  if (!/^[1-9][1-9](9\d{8}|[2-9]\d{7})$/.test(national)) {
    return { error: "WhatsApp inválido: use DDD + número." };
  }

  if (b.consentimento !== true) {
    return { error: "É preciso concordar com o contato e com a Política de Privacidade." };
  }

  const faixa = text(b.nClientes, 10);
  return {
    nome,
    national,
    cidade: text(b.cidade, 80) || null,
    nClientes: (N_CLIENTES as readonly string[]).includes(faixa) ? faixa : null,
    origem: text(b.origem, 60).replace(/[^\w.\-]/g, "") || null,
  };
}
