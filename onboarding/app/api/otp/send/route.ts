import { randomInt, createHash } from "crypto";
import { NextRequest, NextResponse } from "next/server";
import { getPool } from "@/lib/db";
import { LEGAL_VERSION } from "@/lib/legal";
import { isConvertibleTrial } from "@/lib/trial";
import { sendWhatsappText, toWhatsappId } from "@/lib/waha";

const OTP_TTL_MINUTES = 10;

// Rate limit: no máximo N códigos por número dentro da janela de tempo.
// Evita abuso do envio de WhatsApp (custo por mensagem + possível uso
// para spam/enumeração de números) sem precisar de infra nova — conta
// direto na própria tabela onboarding_otps.
const RATE_LIMIT_WINDOW_MINUTES = 15;
const RATE_LIMIT_MAX_REQUESTS = 3;

// Teto global (todos os números juntos): muitos cadastros de uma vez, ou alguém girando números
// diferentes, viram uma rajada de mensagens do mesmo número de WhatsApp, que é o que dá banimento.
// O worker já controla o ritmo do agente; aqui o teto é contado na própria tabela, sem Redis.
const GLOBAL_LIMIT_PER_MINUTE = 6;
const GLOBAL_LIMIT_PER_HOUR = 60;

function hashCode(code: string): string {
  return createHash("sha256").update(code).digest("hex");
}

export async function POST(req: NextRequest) {
  const { nome, telefone, acceptTerms } = await req.json();

  if (!nome?.trim() || !telefone?.trim()) {
    return NextResponse.json({ error: "nome e telefone são obrigatórios" }, { status: 400 });
  }

  if (acceptTerms !== true) {
    return NextResponse.json(
      { error: "é necessário aceitar os Termos de Uso e a Política de Privacidade" },
      { status: 400 }
    );
  }

  const whatsappId = toWhatsappId(telefone);
  const pool = getPool();

  const { rows: existing } = await pool.query(
    `select t.plano, t.status
     from tenant_phones tp join tenants t on t.id = tp.tenant_id
     where tp.whatsapp_id = $1`,
    [whatsappId]
  );
  // Número de um técnico em teste: segue o fluxo (o código prova que o número é dele) e o
  // pagamento converte o teste em assinatura. Qualquer outra conta existente é recusada.
  const conversion = existing.length > 0 && isConvertibleTrial(existing[0]);
  if (existing.length > 0 && !conversion) {
    return NextResponse.json(
      { error: "este número já está associado a uma conta" },
      { status: 409 }
    );
  }

  const { rows: recentRows } = await pool.query(
    `select count(*)::int as count
     from onboarding_otps
     where whatsapp_id = $1
       and created_at > now() - make_interval(mins => $2)`,
    [whatsappId, RATE_LIMIT_WINDOW_MINUTES]
  );
  if (recentRows[0].count >= RATE_LIMIT_MAX_REQUESTS) {
    return NextResponse.json(
      {
        error: `muitas tentativas — aguarde ${RATE_LIMIT_WINDOW_MINUTES} minutos antes de solicitar um novo código`,
      },
      { status: 429 }
    );
  }

  const { rows: globalRows } = await pool.query(
    `select count(*) filter (where created_at > now() - interval '1 minute')::int as minuto,
            count(*)::int as hora
     from onboarding_otps
     where created_at > now() - interval '1 hour'`
  );
  if (
    globalRows[0].minuto >= GLOBAL_LIMIT_PER_MINUTE ||
    globalRows[0].hora >= GLOBAL_LIMIT_PER_HOUR
  ) {
    return NextResponse.json(
      { error: "muitos pedidos no momento — tente novamente em 1 minuto" },
      { status: 429, headers: { "Retry-After": "60" } }
    );
  }

  const code = randomInt(100000, 999999).toString();
  const expiresAt = new Date(Date.now() + OTP_TTL_MINUTES * 60_000);

  await pool.query(
    `insert into onboarding_otps
       (whatsapp_id, code_hash, nome, expires_at,
        terms_version, terms_accepted_at, accept_ip, accept_user_agent)
     values ($1, $2, $3, $4, $5, now(), $6, $7)`,
    [
      whatsappId,
      hashCode(code),
      nome.trim(),
      expiresAt,
      LEGAL_VERSION,
      // Atrás do proxy reverso o IP real vem em x-forwarded-for (primeiro valor).
      req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || null,
      req.headers.get("user-agent")?.slice(0, 300) || null,
    ]
  );

  await sendWhatsappText(
    whatsappId,
    `Seu código de confirmação PoolFluxData é: ${code}\n\nVálido por ${OTP_TTL_MINUTES} minutos.`
  );

  return NextResponse.json({ status: "sent", whatsappId, conversion });
}
