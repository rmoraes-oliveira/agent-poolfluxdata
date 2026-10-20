"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import {
  clearFailures,
  endSession,
  isLockedOut,
  loginOrigin,
  passwordMatches,
  registerFailure,
  requireAdmin,
  startSession,
} from "@/lib/admin-auth";
import { audit } from "@/lib/admin-audit";
import { getPool } from "@/lib/db";
import { trialWelcomeMessage } from "@/lib/messages";
import { sendWhatsappText, toWhatsappId } from "@/lib/waha";

const UUID = /^[0-9a-f-]{36}$/i;

export async function login(formData: FormData): Promise<void> {
  const origin = await loginOrigin();
  if (isLockedOut(origin)) {
    await audit("login_falha", null, "bloqueado por excesso de tentativas");
    redirect("/admin/login?erro=bloqueado");
  }

  if (!passwordMatches(String(formData.get("senha") ?? ""))) {
    registerFailure(origin);
    await audit("login_falha", null, "senha incorreta");
    // Atraso fixo: desestimula tentativa em massa sem depender só do bloqueio.
    await new Promise((resolve) => setTimeout(resolve, 600));
    redirect("/admin/login?erro=senha");
  }

  clearFailures(origin);
  await startSession();
  await audit("login_ok", null);
  redirect("/admin");
}

export async function logout(): Promise<void> {
  await endSession();
  redirect("/admin/login");
}

function trialError(message: string): never {
  redirect(`/admin/trials/new?erro=${encodeURIComponent(message)}`);
}

export async function createTrial(formData: FormData): Promise<void> {
  await requireAdmin();

  const nome = String(formData.get("nome") ?? "").trim();
  const note = String(formData.get("nota") ?? "").trim().slice(0, 500);
  const days = Number(formData.get("dias"));
  const digits = String(formData.get("whatsapp") ?? "").replace(/\D/g, "");
  const leadRaw = String(formData.get("leadId") ?? "");
  const leadId = UUID.test(leadRaw) ? leadRaw : null;

  if (nome.length < 2 || nome.length > 120) trialError("Informe o nome do técnico.");
  if (!Number.isInteger(days) || days < 1 || days > 90) trialError("O teste deve durar de 1 a 90 dias.");
  // Número BR: DDD + 8 ou 9 dígitos, com ou sem o 55 na frente.
  const national = digits.startsWith("55") && digits.length >= 12 ? digits.slice(2) : digits;
  if (national.length < 10 || national.length > 11) trialError("WhatsApp inválido: use DDD + número.");
  const whatsappId = toWhatsappId(national);

  const client = await getPool().connect();
  let tenantId: string;
  let endsAt: Date;
  try {
    await client.query("begin");
    const tenant = await client.query(
      `insert into tenants (nome, plano, status, activated_at, trial_ends_at, admin_note)
       values ($1, 'trial', 'ativo', now(), now() + make_interval(days => $2), $3)
       returning id, trial_ends_at`,
      [nome, days, note || null]
    );
    tenantId = tenant.rows[0].id;
    endsAt = tenant.rows[0].trial_ends_at;
    // verified_at já preenchido: quem libera o acesso é você, não o OTP.
    await client.query(
      `insert into tenant_phones (tenant_id, whatsapp_id, is_primary, verified_at)
       values ($1, $2, true, now())`,
      [tenantId, whatsappId]
    );
    // Veio da lista de interessados: marca como convertido e liga ao técnico criado.
    if (leadId) {
      await client.query(
        `update leads set status = 'convertido', tenant_id = $2 where id = $1`,
        [leadId, tenantId]
      );
    }
    await client.query("commit");
  } catch (err) {
    await client.query("rollback");
    if ((err as { code?: string }).code === "23505") {
      trialError("Esse WhatsApp já está cadastrado em outro técnico.");
    }
    throw err;
  } finally {
    client.release();
  }

  // Melhor esforço: o acesso já está criado, e uma falha de envio não pode desfazê-lo.
  let sent = 1;
  try {
    await sendWhatsappText(whatsappId, trialWelcomeMessage(endsAt, nome));
  } catch {
    sent = 0;
  }
  await audit("criar_teste", tenantId, `${days} dias, boas-vindas ${sent ? "enviadas" : "NAO enviadas"}`);
  revalidatePath("/admin");
  redirect(`/admin/tenants/${tenantId}?novo=1&envio=${sent}`);
}

export async function extendTrial(formData: FormData): Promise<void> {
  await requireAdmin();
  const tenantId = String(formData.get("tenantId") ?? "");
  const days = Number(formData.get("dias"));
  if (!UUID.test(tenantId) || !Number.isInteger(days) || days < 1 || days > 90) {
    redirect("/admin");
  }
  // Estende a partir de hoje se já venceu; reativa o tenant se o scheduler o suspendeu.
  await getPool().query(
    `update tenants
     set trial_ends_at = greatest(coalesce(trial_ends_at, now()), now()) + make_interval(days => $2),
         trial_reminder_sent_at = null,
         status = case when status = 'suspenso' then 'ativo' else status end
     where id = $1 and plano = 'trial'`,
    [tenantId, days]
  );
  await audit("estender_teste", tenantId, `+${days} dias`);
  revalidatePath(`/admin/tenants/${tenantId}`);
  redirect(`/admin/tenants/${tenantId}`);
}

export async function setTenantStatus(formData: FormData): Promise<void> {
  await requireAdmin();
  const tenantId = String(formData.get("tenantId") ?? "");
  const status = String(formData.get("status") ?? "");
  if (!UUID.test(tenantId) || !["ativo", "suspenso"].includes(status)) redirect("/admin");
  // Só alterna entre ativo e suspenso: não mexe em cadastro pendente nem cancelado.
  await getPool().query(
    `update tenants set status = $2 where id = $1 and status in ('ativo', 'suspenso')`,
    [tenantId, status]
  );
  await audit(status === "suspenso" ? "suspender" : "reativar", tenantId);
  revalidatePath(`/admin/tenants/${tenantId}`);
  redirect(`/admin/tenants/${tenantId}`);
}

export async function setNotifyClients(formData: FormData): Promise<void> {
  await requireAdmin();
  const tenantId = String(formData.get("tenantId") ?? "");
  const enable = String(formData.get("enable") ?? "") === "1";
  if (!UUID.test(tenantId)) redirect("/admin");
  await getPool().query("update tenants set notify_clients = $2 where id = $1", [tenantId, enable]);
  await audit(enable ? "ligar_notificacoes" : "desligar_notificacoes", tenantId);
  revalidatePath(`/admin/tenants/${tenantId}`);
  redirect(`/admin/tenants/${tenantId}`);
}


export async function setLeadStatus(formData: FormData): Promise<void> {
  await requireAdmin();
  const id = String(formData.get("leadId") ?? "");
  const status = String(formData.get("status") ?? "");
  if (!UUID.test(id) || !["novo", "contatado", "descartado"].includes(status)) redirect("/admin/funil?aba=interessados");
  // 'convertido' só nasce de createTrial; aqui não se mexe em quem já virou técnico.
  await getPool().query(`update leads set status = $2 where id = $1 and status <> 'convertido'`, [id, status]);
  await audit("lead_status", null, `${status}`);
  revalidatePath("/admin/funil");
  redirect("/admin/funil?aba=interessados");
}

export async function setProspectHandled(formData: FormData): Promise<void> {
  await requireAdmin();
  const id = String(formData.get("whatsappId") ?? "");
  const handled = String(formData.get("handled") ?? "") === "1";
  if (!/^55\d{10,11}@c\.us$/.test(id)) redirect("/admin/funil?aba=prospeccao");
  await getPool().query("update prospects set handled = $2 where whatsapp_id = $1", [id, handled]);
  await audit("prospect_tratada", null, handled ? "tratada" : "reaberta");
  revalidatePath("/admin/funil");
  redirect("/admin/funil?aba=prospeccao");
}

export async function markProspectsContacted(formData: FormData): Promise<void> {
  await requireAdmin();
  const ids = formData.getAll("whatsappId").map(String).filter((id) => /^55\d{10,11}@c\.us$/.test(id)).slice(0, 200);
  if (ids.length > 0) {
    await getPool().query(
      "update prospects set contacted_at = now() where whatsapp_id = any($1::text[]) and contacted_at is null",
      [ids]
    );
    await audit("prospects_abordados", null, `${ids.length}`);
  }
  revalidatePath("/admin/funil");
  redirect("/admin/funil?aba=prospeccao");
}

export async function setProspectOptOut(formData: FormData): Promise<void> {
  await requireAdmin();
  const id = String(formData.get("whatsappId") ?? "");
  const out = String(formData.get("out") ?? "") === "1";
  if (!/^55\d{10,11}@c\.us$/.test(id)) redirect("/admin/funil?aba=prospeccao");
  await getPool().query(
    out
      ? "update prospects set opted_out_at = coalesce(opted_out_at, now()), opt_out_source = coalesce(opt_out_source, 'manual'), handled = true where whatsapp_id = $1"
      : "update prospects set opted_out_at = null, opt_out_source = null where whatsapp_id = $1",
    [id]
  );
  await audit(out ? "prospect_saiu" : "prospect_voltou", null);
  revalidatePath("/admin/funil");
  redirect("/admin/funil?aba=prospeccao");
}

export async function setAiBalance(formData: FormData): Promise<void> {
  await requireAdmin();
  const provider = String(formData.get("provider") ?? "");
  const value = Number(String(formData.get("balance") ?? "").replace(",", "."));
  if (!["openai", "groq"].includes(provider) || !Number.isFinite(value) || value < 0 || value > 100000) redirect("/admin");
  await getPool().query("insert into ai_balances (provider, balance_usd) values ($1, $2)", [provider, value]);
  await audit("saldo_ia", null, provider);
  revalidatePath("/admin");
  redirect("/admin");
}
