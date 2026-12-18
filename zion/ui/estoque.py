"""Estoque do Zion System: lista, entrada/saída/ajuste, alertas e histórico.

Entrada/saída/ajuste usam ``services.adjust_stock`` (exige ``estoque.ajustar``)
e o histórico lê ``stock_moves`` (últimos 50). A seção de estoque baixo usa
``services.get_low_stock``.
"""

import tkinter as tk

from zion import services
from zion import theme as T
from zion.ui.importacao import abrir_importacao
from zion.ui.widgets import (Tabela, aviso, brl, erro, info, modal,
                             parse_numero, perguntar_numero, perguntar_texto,
                             tratar_erro)


class EstoqueFrame(tk.Frame):
    """Tela de estoque."""

    def __init__(self, parent, conn, user, settings, app=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self._montar()

    def _montar(self):
        tk.Label(self, text="Estoque", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_TITLE).pack(anchor="w", padx=16, pady=(14, 4))

        # Seção de estoque baixo em destaque.
        baixo = services.get_low_stock(self.conn)
        faixa = tk.Frame(self, bg="#FDECEA" if baixo else "#E8F5E9",
                         highlightbackground=T.RED if baixo else T.GREEN,
                         highlightthickness=1)
        faixa.pack(fill="x", padx=16, pady=(0, 10))
        if baixo:
            texto = "Estoque baixo: " + ", ".join(
                f"{p['name']} ({p['stock']:g})" for p in baixo)
        else:
            texto = "Nenhum produto com estoque baixo."
        tk.Label(faixa, text=texto, bg="#FDECEA" if baixo else "#E8F5E9",
                 fg=T.RED if baixo else T.GREEN, font=T.FONT_BODY_BOLD,
                 wraplength=1000, justify="left").pack(
                     anchor="w", padx=12, pady=8)

        self.tabela = Tabela(self, [
            ("id", "ID", 50, "e"), ("nome", "Produto", 320, "w"),
            ("categoria", "Categoria", 130, "w"),
            ("estoque", "Estoque", 100, "e"),
            ("minimo", "Mínimo", 90, "e"),
            ("status", "Status", 90, "w")], altura=18)
        self.tabela.pack(fill="both", expand=True, padx=16)
        self.tabela.tree.tag_configure("baixo", foreground=T.RED)
        self.tabela.tree.bind("<Double-Button-1>",
                              lambda _e: self._historico())

        botoes = tk.Frame(self, bg=T.CREAM)
        botoes.pack(fill="x", padx=16, pady=10)
        tk.Button(botoes, text="Entrada", command=lambda: self._movimentar(
            "entrada"), font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
            padx=16, pady=7).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Saída", command=lambda: self._movimentar(
            "saida"), font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
            padx=16, pady=7).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Ajuste", command=lambda: self._movimentar(
            "ajuste"), font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
            padx=16, pady=7).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Histórico", command=self._historico,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=16, pady=7).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Importar Excel",
                  command=lambda: abrir_importacao(
                      self, self.conn, self.user, on_done=self.atualizar),
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=16, pady=7).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Atualizar", command=self.atualizar,
                  font=T.FONT_BUTTON, bg=T.BROWN, fg=T.WHITE,
                  padx=16, pady=7).pack(side="right")
        self.atualizar()

    def atualizar(self):
        linhas = self.conn.execute(
            "SELECT * FROM products WHERE active = 1 ORDER BY name"
        ).fetchall()
        self.tabela.limpar()
        for p in linhas:
            baixo = float(p["stock"]) <= float(p["min_stock"])
            self.tabela.adicionar((
                p["id"], p["name"], p["category"] or "", f"{p['stock']:g}",
                f"{p['min_stock']:g}", "BAIXO" if baixo else "OK"),
                tags=("baixo",) if baixo else ())

    def _produto_selecionado(self):
        sel = self.tabela.selecionado()
        if sel is None:
            aviso(self, "Selecione um produto.")
            return None
        return self.conn.execute("SELECT * FROM products WHERE id = ?",
                                 (sel[0],)).fetchone()

    def _movimentar(self, tipo):
        produto = self._produto_selecionado()
        if produto is None:
            return
        if tipo == "entrada":
            qtd = perguntar_numero(self, "Entrada de estoque",
                                   f"Quantidade de entrada — {produto['name']}:")
            if qtd is None:
                return
            delta, motivo_padrao = qtd, "Entrada manual"
        elif tipo == "saida":
            qtd = perguntar_numero(self, "Saída de estoque",
                                   f"Quantidade de saída — {produto['name']}:")
            if qtd is None:
                return
            delta, motivo_padrao = -qtd, "Saída manual"
        else:
            delta = perguntar_numero(
                self, "Ajuste de estoque",
                f"Ajuste de {produto['name']} (positivo = entrada,"
                " negativo = saída):", permitir_negativo=True)
            if delta is None:
                return
            motivo_padrao = "Ajuste manual"
        motivo = perguntar_texto(self, "Motivo", "Motivo:",
                                 padrao=motivo_padrao)
        if motivo is None:
            return
        try:
            services.adjust_stock(self.conn, self.user, produto["id"], delta,
                                  motivo or motivo_padrao)
        except (ValueError, PermissionError) as exc:
            erro(self, exc)
            return
        info(self, f"Estoque de {produto['name']} atualizado.")
        self.atualizar()

    def _historico(self):
        produto = self._produto_selecionado()
        if produto is None:
            return
        janela = modal(self, f"Histórico — {produto['name']}", 640, 420)
        tabela = Tabela(janela, [
            ("data", "Data", 170, "w"), ("tipo", "Tipo", 90, "w"),
            ("qtd", "Qtd", 90, "e"), ("motivo", "Motivo", 260, "w")],
            altura=16)
        tabela.pack(fill="both", expand=True, padx=12, pady=12)
        movimentos = self.conn.execute(
            "SELECT * FROM stock_moves WHERE product_id = ?"
            " ORDER BY id DESC LIMIT 50", (produto["id"],)).fetchall()
        for mov in movimentos:
            tabela.adicionar((mov["created_at"], mov["type"],
                              f"{mov['qty']:g}", mov["reason"] or ""))
        tk.Button(janela, text="Fechar", command=janela.destroy,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=14, pady=6).pack(pady=(0, 12))
