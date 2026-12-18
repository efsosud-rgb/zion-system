"""Ponto de entrada do Zion System (Garcia Rações).

Uso:
    python3 main.py               # abre a tela de login
    python3 main.py --db :memory: # banco em memória (testes)
    python3 main.py --smoke       # login automático admin/1234, abre o
                                  # Dashboard e fecha sozinho após ~1,5 s
"""

import argparse
import sys
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from zion import observability, services
from zion import __version__
from zion.db import default_db_path, get_connection, init_db
from zion.seed import seed_demo_data
from zion.ui.app import App
from zion.ui.login import LoginWindow


def _abrir_app(root, conn, user, db_path, mostrar_login):
    """Cria o App dentro da janela principal."""
    root.deiconify()
    root.state("zoomed")
    app = App(root, conn, user, db_path=db_path,
              on_logout=lambda: _mostrar_login(root, conn, db_path))
    app.pack(fill="both", expand=True)


def _mostrar_login(root, conn, db_path):
    """Mostra a tela de login (janela principal fica oculta)."""
    for filho in root.winfo_children():
        filho.destroy()
    root.withdraw()

    def _ao_logar(user):
        _abrir_app(root, conn, user, db_path, _mostrar_login)

    LoginWindow(root, conn, _ao_logar)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="main.py", description="Zion System — Garcia Rações")
    parser.add_argument("--smoke", action="store_true",
                        help="abre o app com login automático e fecha sozinho")
    parser.add_argument("--db", default=None,
                        help="caminho do banco SQLite (padrão: zion.db)")
    args = parser.parse_args(argv)

    db_path = args.db if args.db is not None else str(default_db_path())
    conn = get_connection(args.db)
    init_db(conn)
    seed_demo_data(conn)

    # Observabilidade local: log em arquivo (logs/zion.log ao lado do
    # banco) ou só em memória quando o banco é :memory:. A pasta pode
    # ser sobrescrita pela variável de ambiente ZION_LOG_DIR.
    pasta_logs = observability.pasta_por_ambiente()
    if pasta_logs is not None:
        observability.configure(log_dir=pasta_logs)
    elif str(db_path) != ":memory:":
        observability.configure(db_path=db_path)
    observability.registrar_operacao(
        "app.iniciar", detalhe=f"Zion System {__version__}")

    root = tk.Tk()
    root.title("Zion System — Garcia Rações")

    if args.smoke:
        user = services.authenticate(conn, "admin", "1234")
        if user is None:
            print("SMOKE FALHOU: não foi possível autenticar admin/1234",
                  file=sys.stderr)
            return 1
        app = App(root, conn, user, db_path=db_path)
        app.pack(fill="both", expand=True)
        root.after(1500, root.destroy)
        root.mainloop()
        print("SMOKE OK")
        return 0

    _mostrar_login(root, conn, db_path)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
