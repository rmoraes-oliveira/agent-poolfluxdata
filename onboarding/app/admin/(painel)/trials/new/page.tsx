import { requireAdmin } from "@/lib/admin-auth";

import { createTrial } from "../../../actions";

export const dynamic = "force-dynamic";

export default async function NewTrial({
  searchParams,
}: {
  searchParams: Promise<{ erro?: string; nome?: string; whatsapp?: string; lead?: string; nota?: string }>;
}) {
  await requireAdmin();
  const { erro, nome, whatsapp, lead, nota } = await searchParams;

  return (
    <>
      <h1>Novo acesso de teste</h1>
      <p className="muted">
        Cria o técnico já ativo, sem cobrança e sem passar pelo código de confirmação. Ele recebe
        as boas-vindas no WhatsApp e, ao fim do prazo, o acesso é suspenso automaticamente.
      </p>
      {erro && <div className="msg err">{erro}</div>}
      <form action={createTrial} className="stack">
        {lead && <input type="hidden" name="leadId" value={lead} />}
        <label>Nome do técnico
          <input name="nome" maxLength={120} defaultValue={nome} required />
        </label>
        <label>WhatsApp (DDD + número)
          <input name="whatsapp" inputMode="tel" placeholder="11 99999-8888" defaultValue={whatsapp} required />
        </label>
        <label>Duração do teste (dias)
          <input name="dias" type="number" min={1} max={90} defaultValue={14} required />
        </label>
        <label>Anotação interna (opcional)
          <textarea name="nota" rows={3} maxLength={500} defaultValue={nota} placeholder="Quem é, quem indicou, o que vamos observar…" />
        </label>
        <button className="btn" type="submit">Criar acesso e enviar boas-vindas</button>
      </form>
    </>
  );
}
