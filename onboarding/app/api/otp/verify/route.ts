import { createHash } from "crypto";
import { NextRequest, NextResponse } from "next/server";
import { getPool } from "@/lib/db";
import { isConvertibleTrial } from "@/lib/trial";

const MAX_ATTEMPTS = 5;

function hashCode(code: string): string {
  return createHash("sha256").update(code).digest("hex");
}

export async function POST(req: NextRequest) {
  const { whatsappId, code } = await req.json();

  if (!whatsappId || !code) {
    return NextResponse.json({ error: "whatsappId e code são obrigatórios" }, { status: 400 });
  }

  const pool = getPool();
  const client = await pool.connect();

  try {
    await client.query("begin");

    const { rows } = await client.query(
      `select id, code_hash, nome, attempts, expires_at, confirmed_at,
              terms_version, terms_accepted_at, accept_ip, accept_user_agent
       from onboarding_otps
       where whatsapp_id = $1
       order by created_at desc
       limit 1
       for update`,
      [whatsappId]
    );

    const otp = rows[0];
    if (!otp) {
      await client.query("rollback");
      return NextResponse.json({ error: "código não encontrado, solicite um novo" }, { status: 404 });
    }
    if (otp.confirmed_at) {
      await client.query("rollback");
      return NextResponse.json({ error: "código já utilizado" }, { status: 409 });
    }
    if (new Date(otp.expires_at) < new Date()) {
      await client.query("rollback");
      return NextResponse.json({ error: "código expirado, solicite um novo" }, { status: 410 });
    }
    if (otp.attempts >= MAX_ATTEMPTS) {
      await client.query("rollback");
      return NextResponse.json({ error: "número de tentativas excedido" }, { status: 429 });
    }

    if (hashCode(code) !== otp.code_hash) {
      await client.query(
        "update onboarding_otps set attempts = attempts + 1 where id = $1",
        [otp.id]
      );
      await client.query("commit");
      return NextResponse.json({ error: "código incorreto" }, { status: 401 });
    }

    await client.query(
      "update onboarding_otps set confirmed_at = now() where id = $1",
      [otp.id]
    );

    // Técnico em teste: não cria outro tenant. O código acabou de provar que o número é
    // dele, e o pagamento (webhook do Stripe) converte este mesmo tenant, mantendo clientes,
    // piscinas e histórico. A linha é travada (for update) para o estado não mudar no meio.
    const { rows: existingRows } = await client.query(
      `select t.id, t.plano, t.status
       from tenant_phones tp join tenants t on t.id = tp.tenant_id
       where tp.whatsapp_id = $1
       for update of t`,
      [whatsappId]
    );
    const conversion = existingRows.length > 0 && isConvertibleTrial(existingRows[0]);
    if (existingRows.length > 0 && !conversion) {
      await client.query("rollback");
      return NextResponse.json(
        { error: "este número já está associado a uma conta" },
        { status: 409 }
      );
    }

    let tenantId: string;
    if (conversion) {
      tenantId = existingRows[0].id;
    } else {
      const { rows: tenantRows } = await client.query(
        `insert into tenants (nome, status)
         values ($1, 'pending_payment')
         returning id`,
        [otp.nome]
      );
      tenantId = tenantRows[0].id;

      await client.query(
        `insert into tenant_phones (tenant_id, whatsapp_id, verified_at)
         values ($1, $2, now())`,
        [tenantId, whatsappId]
      );
    }

    if (otp.terms_version && otp.terms_accepted_at) {
      await client.query(
        `insert into terms_acceptances
           (tenant_id, whatsapp_id, terms_version, accepted_at, ip, user_agent)
         values ($1, $2, $3, $4, $5, $6)`,
        [
          tenantId,
          whatsappId,
          otp.terms_version,
          otp.terms_accepted_at,
          otp.accept_ip,
          otp.accept_user_agent,
        ]
      );
    }

    await client.query("commit");

    return NextResponse.json({ status: "verified", tenantId, conversion });
  } catch (err) {
    await client.query("rollback");
    throw err;
  } finally {
    client.release();
  }
}
