#!/usr/bin/env python3
"""Cadastra/lista números de prospecção para o agente NÃO responderem a eles.

  prospects.py add 5511999998888 "Nome" "@perfil"   # cadastra ANTES de enviar a 1ª mensagem
  prospects.py list                                  # respostas pendentes (handled = false)
  prospects.py done 5511999998888                    # marca como tratado à mão

Usa DATABASE_URL (dono do banco ou poolflux_app). Normaliza para o formato do WAHA (55 + DDD + número
@c.us). Números com 9º dígito ausente são aceitos como vêm: confira o formato que o WhatsApp mostra.
"""
import os, re, sys
import psycopg2


def normalize(raw: str) -> str:
    d = re.sub(r"\D", "", raw)
    if not d.startswith("55"):
        d = "55" + d
    if not 12 <= len(d) <= 13:
        sys.exit(f"número inválido: {raw!r} (esperado 55 + DDD + 8/9 dígitos)")
    return f"{d}@c.us"


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("add", "list", "done"):
        sys.exit(__doc__)
    cmd = sys.argv[1]
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    with conn, conn.cursor() as cur:
        if cmd == "add":
            wid = normalize(sys.argv[2])
            nome = sys.argv[3] if len(sys.argv) > 3 else None
            perfil = sys.argv[4] if len(sys.argv) > 4 else None
            cur.execute("insert into prospects (whatsapp_id, nome, perfil) values (%s,%s,%s) "
                        "on conflict (whatsapp_id) do nothing", (wid, nome, perfil))
            print(("cadastrado " if cur.rowcount else "já existia ") + wid)
        elif cmd == "done":
            cur.execute("update prospects set handled = true where whatsapp_id = %s", (normalize(sys.argv[2]),))
            print("ok" if cur.rowcount else "não encontrado")
        else:
            cur.execute("select whatsapp_id, coalesce(nome, perfil, ''), replied_at, reply_count, last_reply "
                        "from prospects where replied_at is not null and not handled order by replied_at desc")
            for w, n, at, c, r in cur.fetchall():
                print(f"{w}  {n}  {at:%d/%m %H:%M}  ({c}x)  {r!r}")


main()
