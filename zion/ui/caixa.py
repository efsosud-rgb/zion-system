"""Caixa do Zion System: abertura/fechamento, sangria/suprimento e relatório
de fechamento.

Usa ``services.open_cash_register``, ``services.register_cash_move`` e
``services.close_cash_register``. O relatório de fechamento traz os totais
por método de pagamento do caixa (SQL em ``sale_payments`` + ``sales``).
"""

import tkinter as tk

from zion import services
from zion import theme as T
from zion.ui.widgets import (brl, erro, info, modal, parse_brl,
                             perguntar_numero, perguntar_texto, tratar_erro)


class CaixaFrame(tk.Frame):
    """Tela do caixa."""

    def __init__(self, parent, conn, user, settings, app=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self._montar()

    def _montar(self):
        tk.Label(self, text="Caixa", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_TITLE).pack(anchor="w", padx=16, pady=(14, 4))
        self.lbl_estado = tk.Label(self, text="", bg=T.CREAM, fg=T.TEXT,
                                   font=T.FONT_BODY, wraplength=800,
                                   justify="left")
        self.lbl_estado.pack(anchor="w", padx=16, pady=(0, 6))
        self.lbl_esperado = tk.Label(self, text="", bg=T.CREAM, fg=T.BROWN,
                                     font=T.FONT_SUBTITLE)
        self.lbl_esperado.pack(anchor="w", padx=16, pady=(0, 14))

        botoes = tk.Frame(self, bg=T.CREAM)
        botoes.pack(fill="x", padx=16)
        self.btn_abrir = tk.Button(botoes, text="Abrir caixa",
                                   command=self._abrir, font=T.FONT_BUTTON,
                                   bg=T.GOLD, fg=T.BROWN_DARK,
                                   padx=16, pady=8)
        self.btn_abrir.pack(side="left", padx=(0, 6))
        self.btn_sangria = tk.Button(botoes, text="Sangria",
                                     command=lambda: self._movimentar("sangria"),
                                     font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                                     padx=16, pady=8)
        self.btn_sangria.pack(side="left", padx=(0, 6))
        self.btn_suprimento = tk.Button(
            botoes, text="Suprimento",
            command=lambda: self._movimentar("suprimento"),
            font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN, padx=16, pady=8)
        self.btn_suprimento.pack(side="left", padx=(0, 6))
        self.btn_fechar = tk.Button(botoes, text="Fechar caixa",
                                    command=self._fechar, font=T.FONT_BUTTON,
                                    bg=T.BROWN, fg=T.WHITE, padx=16, pady=8)
        self.btn_fechar.pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Atualizar", command=self.atualizar,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=16, pady=8).pack(side="right")
        self.atualizar()

    # -- estado ---------------------------------------------------------------
    def _caixa(self):
        return services.get_open_cash_register(self.conn)

    def _esperado_atual(self, caixa):
        dinheiro = self.conn.execute(
            "SELECT COALESCE(SUM(sp.amount), 0) AS total FROM sale_payments sp"
            " JOIN sales s ON s.id = sp.sale_id"
            " WHERE s.cash_register_id = ? AND s.status = 'concluida'"
            " AND sp.method = 'dinheiro'", (caixa["id"],)).fetchone()["total"]
        sangrias = self.conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM finance_entries"
            " WHERE cash_register_id = ? AND category = 'Caixa'"
            " AND type = 'despesa'", (caixa["id"],)).fetchone()["total"]
        suprimentos = self.conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM finance_entries"
            " WHERE cash_register_id = ? AND category = 'Caixa'"
            " AND type = 'receita'", (caixa["id"],)).fetchone()["total"]
        return round(float(caixa["opening_amount"]) + float(dinheiro)
                     - float(sangrias) + float(suprimentos), 2)

    def atualizar(self):
        caixa = self._caixa()
        if caixa is None:
            self.lbl_estado.config(text="Caixa fechado. Abra o caixa para "
                                        "iniciar as vendas do dia.")
            self.lbl_esperado.config(text="")
            self.btn_abrir.config(state="normal")
            self.btn_sangria.config(state="disabled")
            self.btn_suprimento.config(state="disabled")
            self.btn_fechar.config(state="disabled")
            return
        usuario = self.conn.execute(
            "SELECT name FROM users WHERE id = ?", (caixa["user_id"],)
        ).fetchone()
        nome = usuario["name"] if usuario else "—"
        self.lbl_estado.config(
            text=f"Caixa #{caixa['id']} ABERTO — aberto por {nome}, desde "
                 f"{caixa['opened_at']}, fundo de troco "
                 f"{brl(caixa['opening_amount'])}.")
        self.lbl_esperado.config(
            text=f"Valor esperado em dinheiro agora: "
                 f"{brl(self._esperado_atual(caixa))}")
        self.btn_abrir.config(state="disabled")
        self.btn_sangria.config(state="normal")
        self.btn_suprimento.config(state="normal")
        self.btn_fechar.config(state="normal")

    # -- ações ------------------------------------------------------------------
    def _abrir(self):
        valor = perguntar_numero(self, "Abrir caixa",
                                 "Valor do fundo de troco (R$):",
                                 padrao="100,00")
        if valor is None:
            return
        try:
            caixa = services.open_cash_register(self.conn, self.user, valor)
        except (ValueError, PermissionError) as exc:
            erro(self, exc)
            return
        info(self, f"Caixa #{caixa['id']} aberto com fundo de "
                   f"{brl(valor)}.")
        self.atualizar()

    def _movimentar(self, tipo):
        caixa = self._caixa()
        if caixa is None:
            erro(self, "Não há caixa aberto.")
            return
        rotulo = "Sangria" if tipo == "sangria" else "Suprimento"
        valor = perguntar_numero(self, rotulo, f"Valor da {rotulo.lower()} (R$):")
        if valor is None:
            return
        motivo = perguntar_texto(self, "Motivo", "Motivo:")
        if motivo is None:
            return
        try:
            services.register_cash_move(self.conn, self.user, caixa["id"],
                                        tipo, valor, motivo or rotulo)
        except (ValueError, PermissionError) as exc:
            erro(self, exc)
            return
        info(self, f"{rotulo} de {brl(valor)} registrada.")
        self.atualizar()

    def _fechar(self):
        caixa = self._caixa()
        if caixa is None:
            erro(self, "Não há caixa aberto.")
            return
        esperado = self._esperado_atual(caixa)
        contado = perguntar_numero(
            self, "Fechar caixa",
            f"Valor esperado: {brl(esperado)}.\nValor contado em dinheiro (R$):",
            padrao=f"{esperado:.2f}".replace(".", ","))
        if contado is None:
            return
        try:
            fechado = services.close_cash_register(self.conn, self.user,
                                                   caixa["id"], contado)
        except (ValueError, PermissionError) as exc:
            erro(self, exc)
            return
        diferenca = fechado["difference"]
        cor = T.GREEN if diferenca >= 0 else T.RED
        self._relatorio_fechamento(fechado, cor)
        self.atualizar()

    def _relatorio_fechamento(self, caixa, cor_diferenca):
        janela = modal(self, f"Relatório de fechamento — Caixa #{caixa['id']}",
                       520, 480)
        texto = tk.Text(janela, font=("Consolas", 11), bg=T.WHITE, fg=T.TEXT)
        texto.pack(fill="both", expand=True, padx=12, pady=12)
        linhas = []
        linhas.append(f"Caixa #{caixa['id']} — fechado em {caixa['closed_at']}")
        linhas.append(f"Abertura (fundo): {brl(caixa['opening_amount'])}")
        linhas.append("")
        linhas.append("Totais por método de pagamento:")
        totais = self.conn.execute(
            "SELECT sp.method AS method, COALESCE(SUM(sp.amount), 0) AS total"
            " FROM sale_payments sp JOIN sales s ON s.id = sp.sale_id"
            " WHERE s.cash_register_id = ? AND s.status = 'concluida'"
            " GROUP BY sp.method", (caixa["id"],)).fetchall()
        total_vendas = 0.0
        for linha in totais:
            linhas.append(f"  {linha['method'].capitalize():<10}"
                         f" {brl(linha['total'])}")
            total_vendas += float(linha["total"])
        linhas.append(f"  {'TOTAL':<10} {brl(total_vendas)}")
        linhas.append("")
        linhas.append(f"Valor esperado: {brl(caixa['expected_amount'])}")
        linhas.append(f"Valor contado:  {brl(caixa['counted_amount'])}")
        linhas.append(f"Diferença:      {brl(caixa['difference'])}")
        texto.insert("1.0", "\n".join(linhas) + "\n")
        texto.configure(state="disabled")
        tk.Label(janela,
                 text=f"Diferença: {brl(caixa['difference'])}",
                 bg=T.CREAM, fg=cor_diferenca,
                 font=("Segoe UI", 13, "bold")).pack(pady=(0, 6))
        tk.Button(janela, text="Fechar", command=janela.destroy,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=14, pady=6).pack(pady=(0, 12))
