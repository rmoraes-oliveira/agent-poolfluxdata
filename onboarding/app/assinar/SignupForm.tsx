"use client";

import { useEffect, useState } from "react";

type Step = "form" | "otp" | "redirecting" | "resume";

const RESEND_SECONDS = 30;

// Formata como (11) 99999-8888 enquanto digita.
function maskPhone(value: string): string {
  const d = value.replace(/\D/g, "").slice(0, 11);
  if (d.length <= 2) return d;
  if (d.length <= 6) return `(${d.slice(0, 2)}) ${d.slice(2)}`;
  if (d.length <= 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
  return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
}

const STEPS = ["Seus dados", "Confirmar WhatsApp", "Pagamento"];

export default function SignupForm() {
  const [step, setStep] = useState<Step>("form");
  const [nome, setNome] = useState("");
  const [telefone, setTelefone] = useState("");
  const [whatsappId, setWhatsappId] = useState("");
  const [code, setCode] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [tenantId, setTenantId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  // Número de um técnico em teste: o pagamento converte o teste em assinatura (mesma conta).
  const [conversion, setConversion] = useState(false);

  // Volta do Stripe sem concluir o pagamento (cancel_url): a conta já foi
  // verificada, então basta retomar o checkout.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const id = params.get("tenant_id");
    if (id && params.get("cancelado")) {
      setTenantId(id);
      setStep("resume");
    }
  }, []);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  const phoneDigits = telefone.replace(/\D/g, "");
  const formValid = nome.trim().length >= 2 && phoneDigits.length >= 10 && accepted;

  async function sendOtp() {
    setError(null);
    setLoading(true);
    try {
      const res = await fetch("/api/otp/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nome, telefone, acceptTerms: accepted }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error ?? "falha ao enviar código");
      setWhatsappId(data.whatsappId);
      setConversion(Boolean(data.conversion));
      setCode("");
      setCooldown(RESEND_SECONDS);
      setStep("otp");
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleSendOtp(e: React.FormEvent) {
    e.preventDefault();
    await sendOtp();
  }

  async function handleVerifyOtp(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await fetch("/api/otp/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ whatsappId, code }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error ?? "código inválido");
      setTenantId(data.tenantId);
      setStep("redirecting");
      await goToCheckout(data.tenantId);
    } catch (err: any) {
      setError(err.message);
      setLoading(false);
    }
  }

  async function goToCheckout(id: string) {
    setError(null);
    const res = await fetch("/api/stripe/checkout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tenantId: id }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.error ?? "falha ao iniciar pagamento");
      setStep(tenantId || id ? "resume" : "otp");
      setLoading(false);
      return;
    }
    window.location.href = data.url;
  }

  const current = step === "form" ? 0 : step === "otp" ? 1 : 2;

  return (
    <div className="formcard">
      <ol className="stepper" aria-label="Etapas">
        {STEPS.map((label, i) => (
          <li key={label} className={i === current ? "on" : i < current ? "done" : ""} aria-current={i === current ? "step" : undefined}>
            <span className="dot">{i < current ? "✓" : i + 1}</span>
            <span className="lbl">{label}</span>
            {i < STEPS.length - 1 && <span className="bar" />}
          </li>
        ))}
      </ol>

      {error && <div className="alert" role="alert">{error}</div>}

      {step === "form" && (
        <form onSubmit={handleSendOtp} noValidate>
          <h2>Crie sua conta</h2>
          <p className="sub">Leva menos de dois minutos. Você confirma o seu número por um código no WhatsApp.</p>
          <label className="field">
            <span>Nome</span>
            <input
              className="input"
              required
              autoComplete="name"
              value={nome}
              onChange={(e) => setNome(e.target.value)}
              placeholder="Seu nome ou o da sua empresa"
            />
          </label>
          <label className="field">
            <span>WhatsApp (com DDD)</span>
            <input
              className="input"
              required
              type="tel"
              inputMode="tel"
              autoComplete="tel-national"
              value={telefone}
              onChange={(e) => setTelefone(maskPhone(e.target.value))}
              placeholder="(11) 99999-8888"
            />
          </label>
          <label className="check">
            <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
            <span>
              Li e aceito os <a href="/termos" target="_blank">Termos de Uso</a> e a{" "}
              <a href="/privacidade" target="_blank">Política de Privacidade</a>.
            </span>
          </label>
          <button type="submit" className="btn btn-primary" disabled={loading || !formValid}>
            {loading ? "Enviando código…" : "Receber código no WhatsApp"}
          </button>
        </form>
      )}

      {step === "otp" && (
        <form onSubmit={handleVerifyOtp}>
          <h2>Digite o código</h2>
          <p className="sub">
            Enviamos um código de 6 dígitos para o WhatsApp <strong>{telefone}</strong>. Ele vale por 10 minutos.
          </p>
          {conversion && (
            <p className="sub">
              Encontramos o seu <strong>acesso de teste</strong>. Ao assinar, você continua com os
              mesmos clientes, piscinas e visitas.
            </p>
          )}
          <label className="field">
            <span className="sr-only" style={{ position: "absolute", left: -9999 }}>Código de 6 dígitos</span>
            <input
              className="input code"
              required
              autoFocus
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9]*"
              maxLength={6}
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
              placeholder="······"
              aria-label="Código de 6 dígitos"
            />
          </label>
          <button type="submit" className="btn btn-primary" disabled={loading || code.length !== 6}>
            {loading ? "Confirmando…" : "Confirmar e ir para o pagamento"}
          </button>
          <div className="row-links">
            <button type="button" className="linkbtn" onClick={() => { setError(null); setStep("form"); }}>
              Alterar número
            </button>
            <button type="button" className="linkbtn" disabled={cooldown > 0 || loading} onClick={sendOtp}>
              {cooldown > 0 ? `Reenviar código em ${cooldown}s` : "Reenviar código"}
            </button>
          </div>
        </form>
      )}

      {step === "redirecting" && (
        <div className="center-note">
          <div className="spin" role="status" aria-label="Carregando" />
          <h2>Número confirmado!</h2>
          <p className="sub">Levando você ao pagamento seguro do Stripe…</p>
        </div>
      )}

      {step === "resume" && (
        <div>
          <h2>Falta só o pagamento</h2>
          <p className="sub">
            Seu WhatsApp já está confirmado. Conclua a assinatura para liberar o assistente.
          </p>
          <button
            type="button"
            className="btn btn-primary"
            disabled={loading}
            onClick={async () => { setLoading(true); await goToCheckout(tenantId); }}
          >
            {loading ? "Abrindo pagamento…" : "Ir para o pagamento"}
          </button>
        </div>
      )}
    </div>
  );
}
