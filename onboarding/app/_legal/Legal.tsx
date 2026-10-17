import { LEGAL_VERSION } from "@/lib/legal";

import "../landing.css";

// Dados que só o responsável pelo serviço conhece. Aparecem destacados em
// amarelo na página para não serem publicados sem preenchimento.
export const Ph = ({ children }: { children: React.ReactNode }) => <mark>[{children}]</mark>;

export function Shell({ children, cta = true }: { children: React.ReactNode; cta?: boolean }) {
  return (
    <div className="lp">
      <header className="nav">
        <a href="/" className="brand"><img src="/icon.svg" alt="" width={28} height={28} className="brand-icon" />PoolFlux</a>
        {cta && <a href="/assinar" className="btn btn-primary btn-sm">Assinar</a>}
      </header>
      {children}
      <footer className="foot">
        <div className="wrap">
          <span>© {new Date().getFullYear()} PoolFlux</span>
          <span className="foot-links">
            <a href="/tutorial">Tutorial</a>
            <a href="/termos">Termos de Uso</a>
            <a href="/privacidade">Política de Privacidade</a>
          </span>
        </div>
      </footer>
    </div>
  );
}

export function LegalPage({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <Shell>
      <main className="legal">
        <h1>{title}</h1>
        <p className="meta">Versão {LEGAL_VERSION} · Última atualização: <Ph>DATA DE PUBLICAÇÃO</Ph></p>
        {children}
      </main>
    </Shell>
  );
}
