import "./admin.css";

export const metadata = {
  title: "Admin — PoolFlux",
  robots: { index: false, follow: false },
};

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return <div className="adm">{children}</div>;
}
