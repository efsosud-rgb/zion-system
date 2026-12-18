"""Painel inicial (Dashboard) do Zion System.

Cards de vendas de hoje, ticket médio, estoque baixo e caixa atual, top 5
produtos do mês, últimas 5 vendas e botões rápidos. Usa
``services.sales_report`` e ``services.get_low_stock``.
"""

import tkinter as tk
from datetime import date

from zion import services
from zion import theme as T
from zion.db import hoje
from zion.ui.widgets import brl


class DashboardFrame(tk.Frame):
    """Painel inicial."""

    def __init__(self, parent, conn, user, settings, app=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self._montar()

    # -- construção ------------------------------------------------------
    def _montar(self):
        tk.Label(self, text="Dashboard", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_TITLE).pack(anchor="w", padx=20, pady=(16, 4))
        tk.Label(self, text="Resumo da loja — hoje",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_BODY).pack(
                     anchor="w", padx=20, pady=(0, 14))

        hoje_str = hoje()
        relatorio = services.sales_report(self.conn, hoje_str, hoje_str)
        baixo = services.get_low_stock(self.conn)
        caixa = services.get_open_cash_register(self.conn)

        # -- cards -------------------------------------------------------
        cards = tk.Frame(self, bg=T.CREAM)
        cards.pack(fill="x", padx=20)
        self._card(cards, "Vendas de hoje",
                   brl(relatorio["total_vendas"]),
                   f"{relatorio['qtd_vendas']} venda(s)")
        self._card(cards, "Ticket médio", brl(relatorio["ticket_medio"]),
                   "por venda hoje")
        self._card(cards, "Itens com estoque baixo", str(len(baixo)),
                   "produto(s) abaixo do mínimo")
        if caixa is not None:
            esperado = caixa["opening_amount"]
            texto_caixa = f"Aberto — fundo {brl(esperado)}"
        else:
            texto_caixa = "Fechado"
        self._card(cards, "Caixa atual", texto_caixa,
                   f"aberto em {caixa['opened_at']}" if caixa else
                   "abra o caixa para vender")

        # -- listas ------------------------------------------------------
        meio = tk.Frame(self, bg=T.CREAM)
        meio.pack(fill="both", expand=True, padx=20, pady=16)

        esquerda = tk.Frame(meio, bg=T.WHITE, highlightbackground=T.GREY_BORDER,
                            highlightthickness=1)
        esquerda.pack(side="left", fill="both", expand=True, padx=(0, 8))
        tk.Label(esquerda, text="Top 5 produtos do mês", bg=T.WHITE,
                 fg=T.BROWN, font=T.FONT_SUBTITLE).pack(anchor="w",
                                                         padx=14, pady=10)
        primeiro_dia = date.today().replace(day=1).isoformat()
        rel_mes = services.sales_report(self.conn, primeiro_dia, hoje_str)
        for item in rel_mes["top_produtos"][:5]:
            tk.Label(esquerda,
                     text=f"{item['product_name']} — {item['qty']:g} un. · "
                          f"{brl(item['total'])}",
                     bg=T.WHITE, fg=T.TEXT, font=T.FONT_BODY,
                     anchor="w").pack(fill="x", padx=14, pady=2)
        if not rel_mes["top_produtos"]:
            tk.Label(esquerda, text="Nenhuma venda neste mês ainda.",
                     bg=T.WHITE, fg=T.TEXT_MUTED,
                     font=T.FONT_BODY).pack(anchor="w", padx=14, pady=2)

        direita = tk.Frame(meio, bg=T.WHITE, highlightbackground=T.GREY_BORDER,
                           highlightthickness=1)
        direita.pack(side="right", fill="both", expand=True, padx=(8, 0))
        tk.Label(direita, text="Últimas 5 vendas", bg=T.WHITE, fg=T.BROWN,
                 font=T.FONT_SUBTITLE).pack(anchor="w", padx=14, pady=10)
        vendas = self.conn.execute(
            "SELECT s.id, s.created_at, s.total FROM sales s"
            " WHERE s.status = 'concluida' ORDER BY s.id DESC LIMIT 5"
        ).fetchall()
        for venda in vendas:
            metodos = self.conn.execute(
                "SELECT method FROM sale_payments WHERE sale_id = ?",
                (venda["id"],)).fetchall()
            metodos_txt = ", ".join(m["method"] for m in metodos) or "—"
            tk.Label(direita,
                     text=f"#{venda['id']} · {venda['created_at']} · "
                          f"{brl(venda['total'])} · {metodos_txt}",
                     bg=T.WHITE, fg=T.TEXT, font=T.FONT_BODY,
                     anchor="w").pack(fill="x", padx=14, pady=2)
        if not vendas:
            tk.Label(direita, text="Nenhuma venda registrada ainda.",
                     bg=T.WHITE, fg=T.TEXT_MUTED,
                     font=T.FONT_BODY).pack(anchor="w", padx=14, pady=2)

        # -- botões rápidos ----------------------------------------------
        acoes = tk.Frame(self, bg=T.CREAM)
        acoes.pack(fill="x", padx=20, pady=(0, 20))
        self._botao_acao(acoes, "Nova venda (F2)",
                         lambda: self.app.show("pdv") if self.app else None)
        self._botao_acao(acoes, "Abrir/Fechar caixa",
                         lambda: self.app.show("caixa") if self.app else None)
        self._botao_acao(acoes, "Cadastrar produto",
                         lambda: self.app.show("cadastros", tab="produtos")
                         if self.app else None)

    def _card(self, parent, titulo, valor, detalhe):
        cartao = tk.Frame(parent, bg=T.WHITE, highlightbackground=T.GREY_BORDER,
                          highlightthickness=1, padx=14, pady=10)
        cartao.pack(side="left", fill="both", expand=True, padx=4)
        tk.Label(cartao, text=titulo, bg=T.WHITE, fg=T.TEXT_MUTED,
                 font=T.FONT_SMALL_BOLD, anchor="w").pack(fill="x")
        tk.Label(cartao, text=valor, bg=T.WHITE, fg=T.BROWN,
                 font=("Segoe UI", 16, "bold"), anchor="w").pack(fill="x",
                                                                  pady=(2, 0))
        tk.Label(cartao, text=detalhe, bg=T.WHITE, fg=T.TEXT_MUTED,
                 font=T.FONT_SMALL, anchor="w").pack(fill="x")

    def _botao_acao(self, parent, texto, comando):
        tk.Button(parent, text=texto, command=comando, font=T.FONT_BUTTON,
                  bg=T.BROWN, fg=T.WHITE, activebackground=T.BROWN_LIGHT,
                  padx=16, pady=9).pack(side="left", padx=(0, 10))
