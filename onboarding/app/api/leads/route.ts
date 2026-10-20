import { NextRequest, NextResponse } from "next/server";

import { getPool } from "@/lib/db";
import { parseLead } from "@/lib/leads";
import { LEGAL_VERSION } from "@/lib/legal";
import { notifyOperator } from "@/lib/notify";
import { toWhatsappId } from "@/lib/waha";

// Formulário público: sem login, então precisa de freio. Por IP e no total, contados na própria tabela.
const MAX_PER_IP_HOUR = 5;
const MAX_PER_HOUR = 100;

export async function POST(req: NextRequest) {
  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "pedido inválido" }, { status: 400 });
  }

  // Campo-isca invisível: pessoa não preenche, robô sim. Responde "ok" para não ensinar o robô.
  if (typeof body.site === "string" && body.site.trim() !== "") {
    return NextResponse.json({ status: "ok" });
  }

  const lead = parseLead(body);
  if ("error" in lead) return NextResponse.json({ error: lead.error }, { status: 400 });

  const ip = req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || null;
  const pool = getPool();

  const { rows } = await pool.query(
    `select count(*) filter (where ip = $1)::int as do_ip, count(*)::int as total
     from leads where created_at > now() - interval '1 hour'`,
    [ip]
  );
  if ((ip && rows[0].do_ip >= MAX_PER_IP_HOUR) || rows[0].total >= MAX_PER_HOUR) {
    return NextResponse.json({ error: "muitos pedidos agora — tente novamente mais tarde" }, { status: 429 });
  }

  // Mesmo número de novo: não duplica e não revela se já existia.
  const inserted = await pool.query(
    `insert into leads (nome, whatsapp_id, cidade, n_clientes, origem, consent_version, ip, user_agent)
     values ($1, $2, $3, $4, $5, $6, $7, $8)
     on conflict (whatsapp_id) do nothing
     returning id`,
    [
      lead.nome,
      toWhatsappId(lead.national),
      lead.cidade,
      lead.nClientes,
      lead.origem,
      LEGAL_VERSION,
      ip,
      req.headers.get("user-agent")?.slice(0, 300) || null,
    ]
  );
  // Aviso na hora: quem responde no mesmo dia converte mais. Só para pedido novo (não para o repetido).
  if (inserted.rowCount) {
    await notifyOperator(
      `🆕 Novo interessado no teste: ${lead.nome}` +
        (lead.cidade ? ` (${lead.cidade})` : "") +
        (lead.nClientes ? ` · ${lead.nClientes} clientes` : "") +
        `\nWhatsApp: +55 ${lead.national}` +
        (lead.origem ? `\nOrigem: ${lead.origem}` : "") +
        `\nLibere em /admin/funil?aba=interessados (painel local).`
    );
  }
  return NextResponse.json({ status: "ok" });
}
