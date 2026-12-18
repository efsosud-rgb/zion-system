"""Tela de login do Zion System (Garcia Rações).

Reproduz o layout de referência: janela 1100x650, painel esquerdo marrom
com a identidade da loja e painel direito creme com o formulário de acesso
(usuário + PIN). Autentica com ``services.authenticate`` e devolve o usuário
via callback ``on_login(user)``.
"""

import tkinter as tk

from zion import assets, services
from zion import theme as T


class LoginWindow(tk.Toplevel):
    """Janela de login (modal sobre a janela principal, ainda oculta)."""

    def __init__(self, parent, conn, on_login):
        super().__init__(parent)
        self.conn = conn
        self.on_login = on_login
        self.title("Zion System — Login")
        self.geometry("1100x650")
        self.resizable(False, False)
        self.configure(bg=T.CREAM_LIGHT)
        self.protocol("WM_DELETE_WINDOW", self._fechar_app)
        self._montar()
        self._centralizar()

    # -- construção ------------------------------------------------------
    def _centralizar(self):
        self.update_idletasks()
        largura, altura = 1100, 650
        x = (self.winfo_screenwidth() - largura) // 2
        y = (self.winfo_screenheight() - altura) // 2
        self.geometry(f"{largura}x{altura}+{x}+{y}")

    def _montar(self):
        # Painel esquerdo: Canvas com a capa do sistema (Chow Chow 3D na
        # loja pet) como fundo e os textos desenhados por cima. Sem a capa
        # (arquivo ausente), o Canvas fica no marrom sólido de antes.
        esquerda = tk.Canvas(self, bg=T.BROWN_DARK, width=495, height=650,
                             highlightthickness=0)
        esquerda.pack(side="left", fill="y")
        esquerda.pack_propagate(False)
        self._montar_esquerda(esquerda)

        direita = tk.Frame(self, bg=T.CREAM_LIGHT)
        direita.pack(side="right", fill="both", expand=True)
        self._montar_direita(direita)

    def _montar_esquerda(self, tela):
        capa = assets.get_cover_image((495, 650))
        if capa is not None:
            self._capa_img = capa  # guarda a referência p/ não sumir
            tela.create_image(0, 0, anchor="nw", image=capa)
            # O véu escuro nas faixas de texto já está embutido no PNG
            # (ver a geração em zion/assets/capa_zion.png) — nada de
            # pontilhado por cima, para a capa ficar limpa.

        # Topo: quadrado dourado + nome + tagline.
        tela.create_rectangle(36, 36, 64, 64, fill=T.GOLD, outline=T.GOLD)
        tela.create_text(50, 50, text="Z", fill=T.BROWN_DARK,
                         font=("Segoe UI", 14, "bold"))
        tela.create_text(76, 50, text="Zion System", fill=T.WHITE,
                         font=("Segoe UI", 18, "bold"), anchor="w")
        tela.create_text(36, 78, text="Gestão inteligente para pet shops",
                         fill="#C9BBA6", font=("Segoe UI", 10), anchor="w")

        # Meio: identidade da loja.
        tela.create_text(36, 225, text="G A R C I A   R A Ç Õ E S",
                         fill=T.GOLD, font=("Segoe UI", 11, "bold"),
                         anchor="w")
        tela.create_text(36, 262, text="Sua loja inteira.", fill=T.WHITE,
                         font=("Segoe UI", 30, "bold"), anchor="w")
        tela.create_text(36, 302, text="Um único sistema.", fill=T.GOLD,
                         font=("Segoe UI", 30, "bold"), anchor="w")
        tela.create_text(
            36, 340,
            text="Vendas, estoque, financeiro e NFC-e em uma operação "
                 "simples, rápida e feita para a sua rotina.",
            fill="#C9BBA6", font=("Segoe UI", 11), anchor="nw",
            width=420, justify="left")

        # Selos em linha.
        x = 36
        for selo in ("PDV ágil", "Venda a granel", "Acesso seguro"):
            largura = 24 + len(selo) * 8
            tela.create_rectangle(x, 448, x + largura, 478, fill=T.BROWN_DARK,
                                  outline=T.GOLD)
            tela.create_text(x + largura / 2, 463, text=selo, fill=T.GOLD,
                             font=T.FONT_SMALL_BOLD)
            x += largura + 10

        # Rodapé.
        tela.create_text(36, 622,
                         text="Funciona localmente, mesmo sem internet.",
                         fill="#8F7D68", font=("Segoe UI", 10), anchor="w")

    def _montar_direita(self, painel):
        centro = tk.Frame(painel, bg=T.CREAM_LIGHT)
        centro.pack(expand=True, fill="both", padx=70)

        # Logo Garcia Rações (com fallback para círculo dourado "GR").
        logo = assets.get_logo_image((110, 110))
        if logo is not None:
            self._logo_img = logo  # guarda a referência p/ o PhotoImage não sumir
            tk.Label(centro, image=logo, bg=T.CREAM_LIGHT).pack(pady=(10, 6))
        else:
            tela = tk.Canvas(centro, width=110, height=110, bg=T.CREAM_LIGHT,
                             highlightthickness=0)
            tela.pack(pady=(10, 6))
            tela.create_oval(5, 5, 105, 105, fill=T.GOLD, outline=T.GOLD)
            tela.create_text(55, 55, text="GR", fill=T.BROWN_DARK,
                             font=("Segoe UI", 28, "bold"))

        tk.Label(centro, text="BEM-VINDO AO ZION SYSTEM", bg=T.CREAM_LIGHT,
                 fg=T.GOLD_DARK, font=("Segoe UI", 10, "bold")).pack(pady=(6, 2))
        tk.Label(centro, text="Acesse sua conta", bg=T.CREAM_LIGHT,
                 fg=T.BROWN, font=("Segoe UI", 26, "bold")).pack()
        tk.Label(centro, text="Entre com seu usuário e PIN de acesso.",
                 bg=T.CREAM_LIGHT, fg=T.TEXT_MUTED,
                 font=T.FONT_BODY).pack(pady=(4, 18))

        form = tk.Frame(centro, bg=T.CREAM_LIGHT)
        form.pack(fill="x")
        tk.Label(form, text="Usuário", bg=T.CREAM_LIGHT, fg=T.TEXT,
                 font=T.FONT_BODY_BOLD).pack(anchor="w")
        self.usuario_entry = tk.Entry(form, font=("Segoe UI", 13))
        self.usuario_entry.pack(fill="x", ipady=7, pady=(2, 12))
        self.usuario_entry.insert(0, "admin")

        tk.Label(form, text="PIN de acesso", bg=T.CREAM_LIGHT, fg=T.TEXT,
                 font=T.FONT_BODY_BOLD).pack(anchor="w")
        self.pin_entry = tk.Entry(form, font=("Segoe UI", 13), show="•")
        self.pin_entry.pack(fill="x", ipady=7, pady=(2, 16))
        self.pin_entry.bind("<Return>", lambda _e: self._entrar())

        tk.Button(form, text="Entrar no sistema ›", command=self._entrar,
                  font=("Segoe UI", 13, "bold"), bg=T.GOLD, fg=T.BROWN_DARK,
                  activebackground=T.GOLD_DARK, relief="flat",
                  padx=10, pady=10).pack(fill="x")

        # Caixa de demonstração.
        demo = tk.Frame(centro, bg="#F3EAD3", highlightbackground=T.GOLD,
                        highlightthickness=1)
        demo.pack(fill="x", pady=(18, 0))
        tk.Label(demo, text="Acesso de demonstração",
                 bg="#F3EAD3", fg=T.BROWN, font=T.FONT_BODY_BOLD,
                 anchor="w").pack(fill="x", padx=12, pady=(8, 0))
        tk.Label(demo,
                 text="Usuário admin e PIN 1234. Altere o PIN antes de "
                      "usar na loja.",
                 bg="#F3EAD3", fg=T.TEXT_MUTED, font=T.FONT_SMALL,
                 anchor="w", wraplength=380, justify="left").pack(
                     fill="x", padx=12, pady=(2, 8))

        self.pin_entry.focus_set()

    # -- ações -----------------------------------------------------------
    def _entrar(self):
        usuario = self.usuario_entry.get().strip()
        pin = self.pin_entry.get()
        user = services.authenticate(self.conn, usuario, pin)
        if user is None:
            tk.messagebox.showerror("Login inválido",
                                    "Usuário ou PIN inválidos.",
                                    parent=self)
            self.pin_entry.delete(0, tk.END)
            self.pin_entry.focus_set()
            return
        self.destroy()
        self.on_login(user)

    def _fechar_app(self):
        # Fechar o login encerra o aplicativo (janela principal oculta).
        try:
            self.master.destroy()
        except tk.TclError:
            pass
