#!/usr/bin/env python3
"""Atalho no host para o envio de prospecção (roda os comandos dentro do container `outreach`).

  scripts/outreach.py import-prospects prospects_import_alta.csv
  scripts/outreach.py preview --limit 20
  scripts/outreach.py run                 # dry-run: só simula um lote
  scripts/outreach.py run --send          # liga o envio contínuo (pede confirmação)
  scripts/outreach.py status
  scripts/outreach.py stop

Usa os arquivos de produção (.env.prod + compose prod/tunnel) quando .env.prod existe; OUTREACH_DEV=1 força o
compose de desenvolvimento. Detalhes e regras: docs/prospeccao.md.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

if os.path.exists(".env.prod") and not os.environ.get("OUTREACH_DEV"):
    COMPOSE = ["docker", "compose", "--env-file", ".env.prod", "-f", "docker-compose.yml",
               "-f", "docker-compose.prod.yml", "-f", "docker-compose.tunnel.yml"]
else:
    COMPOSE = ["docker", "compose"]
INBOX = "/tmp/outreach_in"


def run(cmd):
    return subprocess.run(cmd).returncode


def inside(args):
    return run(COMPOSE + ["exec", "-T", "outreach", "uv", "run", "python", "-m", "outreach"] + args)


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "import-prospects":
        if len(args) < 2 or not os.path.isfile(args[1]):
            sys.exit("uso: scripts/outreach.py import-prospects ARQUIVO.csv [--queue-name NOME]")
        src = os.path.abspath(args[1])
        if run(COMPOSE + ["exec", "-T", "outreach", "mkdir", "-p", INBOX]) != 0:
            sys.exit("o serviço `outreach` não está rodando (suba com: docker compose ... up -d outreach)")
        files, details = [src], []
        for name in ("leads_cnpj.csv", "leads_googlemaps.csv"):  # cidade/UF para os filtros
            path = os.path.join(os.path.dirname(src), name)
            if os.path.isfile(path):
                files.append(path)
                details += ["--details", INBOX + "/" + name]
        for f in files:
            if run(COMPOSE + ["cp", f, "outreach:" + INBOX + "/" + os.path.basename(f)]) != 0:
                sys.exit("falha ao copiar " + f)
        return inside(["import-prospects", INBOX + "/" + os.path.basename(src)] + args[2:] + details)
    if args[0] == "run" and "--send" in args and "--yes" not in args:
        print("Isto LIGA o envio contínuo de mensagens reais pelo mesmo número do assistente,")
        print("seguindo a janela de horário e o aquecimento. Pare a qualquer momento com `stop`.")
        if input("Digite ENVIAR para confirmar: ").strip() != "ENVIAR":
            sys.exit("cancelado")
    return inside([a for a in args if a != "--yes"])


sys.exit(main())
