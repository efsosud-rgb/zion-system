"""Janela principal do Zion System (após o login).

Barra superior marrom (logo, empresa, usuário + papel, sair, relógio),
menu lateral esquerdo marrom-escuro (itens escondidos conforme a permissão)
e área de conteúdo que troca o frame conforme o menu. Atalhos globais:
F2 PDV, F5 Dashboard, Esc Dashboard. Quando o PDV está ativo, F3/F4/F5/F6/
F8/F9 são despachadas para ele.
"""

import tkinter as tk
from datetime import datetime

from zion import config, nfce, services
from zion import theme as T
from zion.ui import caixa, cadastros, configuracoes, dashboard, estoque, financeiro
from zion.ui import fidelidade, nfce as tela_nfce
from zion.ui import observabilidade, pdv, sincronizacao

# (chave, rótulo, permissão exigida ou None, tela, aba de cadastros)
MENU = [
    ("dashboard", "Dashboard", None, "dashboard", None),
    ("pdv", "PDV (F2)", None, "pdv", None),
    ("produtos", "Produtos", None, "cadastros", "produtos"),
    ("estoque", "Estoque", None, "estoque", None),
    ("clientes", "Clientes", None, "cadastros", "clientes"),
    ("fidelidade", "Fidelidade e promoções", "relatorio.ver",
     "fidelidade", None),
    ("financeiro", "Financeiro", "financeiro.ver", "financeiro", None),
    ("caixa", "Caixa", None, "caixa", None),
    ("nfce", "NFC-e", None, "nfce", None),
    ("usuarios", "Usuários", "usuario.gerenciar", "cadastros", "usuarios"),
    ("observabilidade", "Logs e métricas", "relatorio.ver",
     "observabilidade", None),
    ("sincronizacao", "Sincronização", "relatorio.ver",
     "sincronizacao", None),
    ("configuracoes", "Configurações", "config.alterar", "configuracoes", None),
]

TELAS = {
    "dashboard": dashboard.DashboardFrame,
    "pdv": pdv.PDVFrame,
    "cadastros": cadastros.CadastrosFrame,
    "fidelidade": fidelidade.FidelidadeFrame,
    "estoque": estoque.EstoqueFrame,
    "financeiro": financeiro.FinanceiroFrame,
    "caixa": caixa.CaixaFrame,
    "nfce": tela_nfce.NfceFrame,
    "observabilidade": observabilidade.ObservabilidadeFrame,
    "sincronizacao": sincronizacao.SincronizacaoFrame,
    "configuracoes": configuracoes.ConfiguracoesFrame,
}


class App(tk.Frame):
    """Janela principal. ``App(parent, conn, user, db_path=None)``."""

    def __init__(self, parent, conn, user, db_path=None, on_logout=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.db_path = db_path
        self.on_logout = on_logout
        self.settings = config.load_settings(conn)
        self.nfce_provider = nfce.get_nfce_provider(self.settings)
        self.tela_atual = None
        self.nome_tela_atual = None
        self._montar()
        self._ligar_atalhos()
        self.show("dashboard")

    # -- construção ------------------------------------------------------
    def _montar(self):
        empresa = (self.settings.get("company") or {}).get(
            "name", "Garcia Rações")
        topo = tk.Frame(self, bg=T.BROWN, height=56)
        topo.pack(fill="x")
        topo.pack_propagate(False)
        tk.Label(topo, text="■  Zion System", bg=T.BROWN, fg=T.GOLD,
                 font=("Segoe UI", 16, "bold")).pack(side="left", padx=16)
        tk.Label(topo, text=empresa, bg=T.BROWN, fg=T.WHITE,
                 font=T.FONT_SUBTITLE).pack(side="left", padx=8)
        self.lbl_relogio = tk.Label(topo, text="", bg=T.BROWN, fg=T.WHITE,
                                    font=T.FONT_BODY)
        self.lbl_relogio.pack(side="right", padx=12)
        tk.Button(topo, text="Sair / trocar usuário", command=self._sair,
                  font=T.FONT_SMALL_BOLD, bg=T.BROWN_LIGHT, fg=T.WHITE,
                  activebackground=T.BROWN_DARK, padx=10, pady=4).pack(
                      side="right", padx=6)
        tk.Label(topo,
                 text=f"{self.user.get('name')} ({self.user.get('role')})",
                 bg=T.BROWN, fg="#E8DCC8", font=T.FONT_BODY).pack(
                     side="right", padx=6)
        self._atualizar_relogio()

        corpo = tk.Frame(self, bg=T.CREAM)
        corpo.pack(fill="both", expand=True)

        menu = tk.Frame(corpo, bg=T.BROWN_DARK, width=190)
        menu.pack(side="left", fill="y")
        menu.pack_propagate(False)
        tk.Label(menu, text="MENU", bg=T.BROWN_DARK, fg=T.GOLD,
                 font=T.FONT_SMALL_BOLD).pack(anchor="w", padx=14, pady=12)
        for chave, rotulo, permissao, _tela, _aba in MENU:
            if permissao and not services.has_permission(self.user, permissao):
                continue
            tk.Button(menu, text=rotulo, font=T.FONT_BUTTON, bg=T.BROWN_DARK,
                      fg=T.WHITE, activebackground=T.BROWN,
                      activeforeground=T.GOLD, relief="flat", anchor="w",
                      padx=14, pady=10,
                      command=lambda c=chave: self.show(c)).pack(fill="x")

        self.area = tk.Frame(corpo, bg=T.CREAM)
        self.area.pack(side="right", fill="both", expand=True)

    def _atualizar_relogio(self):
        try:
            if not self.winfo_exists():
                return
            self.lbl_relogio.config(
                text=datetime.now().strftime("%d/%m/%Y %H:%M:%S"))
            self.after(1000, self._atualizar_relogio)
        except tk.TclError:
            pass

    # -- navegação ---------------------------------------------------------
    def show(self, nome, tab=None):
        """Troca a tela de conteúdo. ``nome`` é a chave do MENU."""
        entrada = next((m for m in MENU if m[0] == nome), None)
        if entrada is None:
            raise ValueError(f"Tela desconhecida: {nome}")
        _chave, _rotulo, _perm, tela, aba_menu = entrada
        if self.tela_atual is not None:
            self.tela_atual.destroy()
            self.tela_atual = None
        classe = TELAS[tela]
        kwargs = {}
        if tela == "cadastros":
            kwargs["tab"] = tab or aba_menu or "produtos"
        elif tela == "configuracoes":
            kwargs["db_path"] = self.db_path
        self.tela_atual = classe(self.area, self.conn, self.user,
                                 self.settings, app=self, **kwargs)
        self.tela_atual.pack(fill="both", expand=True)
        self.nome_tela_atual = nome

    def recarregar_settings(self):
        """Recarrega as configurações do banco (após salvar)."""
        self.settings.clear()
        self.settings.update(config.load_settings(self.conn))
        self.nfce_provider = nfce.get_nfce_provider(self.settings)

    def _sair(self):
        if self.on_logout is not None:
            self.destroy()
            self.on_logout()
        else:
            self.master.destroy()

    # -- atalhos globais ------------------------------------------------------
    def _ligar_atalhos(self):
        raiz = self.winfo_toplevel()
        raiz.bind("<F2>", lambda _e: self.show("pdv"))
        raiz.bind("<F5>", self._atalho_f5)
        raiz.bind("<Escape>", lambda _e: self.show("dashboard"))
        raiz.bind("<F3>", self._despachar_pdv("tecla_f3"))
        raiz.bind("<F4>", self._despachar_pdv("tecla_f4"))
        raiz.bind("<F6>", self._despachar_pdv("tecla_f6"))
        raiz.bind("<F8>", self._despachar_pdv("tecla_f8"))
        raiz.bind("<F9>", self._despachar_pdv("tecla_f9"))

    def _atalho_f5(self, _event=None):
        if self.nome_tela_atual == "pdv" and self.tela_atual is not None:
            self.tela_atual.tecla_f5()
        else:
            self.show("dashboard")

    def _despachar_pdv(self, metodo):
        def _handler(_event=None):
            if self.nome_tela_atual == "pdv" and self.tela_atual is not None:
                getattr(self.tela_atual, metodo)()
                return "break"
            return None
        return _handler
