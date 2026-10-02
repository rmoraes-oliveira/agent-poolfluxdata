import { NextRequest, NextResponse } from "next/server";
import { getPool } from "@/lib/db";

// Short-link redirect for payment links sent over WhatsApp — the raw
// Stripe Checkout URL is 200+ chars (hosted-session token in the
// fragment), which renders badly/gets truncated in some WhatsApp
// clients. /c/{chargeId} (chargeId is charges.id, already a UUID —
// no new table needed) does a 302 to the real payment_link stored on
// that row, so the technician/client only ever sees a short URL.
export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ chargeId: string }> }
) {
  const { chargeId } = await params;

  const pool = getPool();
  const { rows } = await pool.query(
    "select payment_link from charges where id = $1",
    [chargeId]
  );
  const link = rows[0]?.payment_link;

  if (!link) {
    return NextResponse.json(
      { error: "link de pagamento não encontrado ou ainda não gerado" },
      { status: 404 }
    );
  }

  return NextResponse.redirect(link);
}
