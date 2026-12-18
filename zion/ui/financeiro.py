"""Financeiro do Zion System: DRE, fluxo de caixa, lançamentos e contas
a pagar/receber.

Filtros por período (padrão: mês atual). DRE e fluxo de caixa usam
``services.dre`` / ``services.cash_flow``; lançamentos usam
``services.add_finance_entry``. Listas podem ser exportadas em CSV.
"""

import tkinter as tk
from datetime import date
from tkinter import ttk

from zion import services
from zion import theme as T
from zion.db import hoje
from zion.ui.widgets import (Tabela, aviso, brl, confirmar, erro, exportar_csv,
                             info, linha_campo, modal, parse_brl,
                             tratar_erro)


class FinanceiroFrame(tk.Frame):
    """Tela do financeiro."""

    def __init__(self, parent, conn, user, settings, app=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self._montar()

    # -- construção ------------------------------------------------------
    def _montar(self):
        if not services.has_permission(self.user, "financeiro.ver"):
            tk.Label(self, text="Sem permissão para ver o financeiro.",
                     bg=T.CREAM, fg=T.RED, font=T.FONT_SUBTITLE).pack(
                         pady=40)
            return
        tk.Label(self, text="Financeiro", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_TITLE).pack(anchor="w", padx=16, pady=(14, 4))

        filtros = tk.Frame(self, bg=T.CREAM)
        filtros.pack(fill="x", padx=16, pady=(0, 8))
        tk.Label(filtros, text="De:", bg=T.CREAM, fg=T.TEXT,
                 font=T.FONT_BODY_BOLD).pack(side="left")
        self.inicio = tk.Entry(filtros, font=T.FONT_BODY, width=12)
        self.inicio.pack(side="left", padx=(4, 12))
        tk.Label(filtros, text="Até:", bg=T.CREAM, fg=T.TEXT,
                 font=T.FONT_BODY_BOLD).pack(side="left")
        self.fim = tk.Entry(filtros, font=T.FONT_BODY, width=12)
        self.fim.pack(side="left", padx=(4, 12))
        self.inicio.insert(0, date.today().replace(day=1).isoformat())
        self.fim.insert(0, hoje())
        tk.Button(filtros, text="Atualizar", command=self._atualizar_tudo,
                  font=T.FONT_BUTTON, bg=T.BROWN, fg=T.WHITE,
                  padx=12).pack(side="left")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.aba_dre = tk.Frame(self.notebook, bg=T.CREAM)
        self.aba_fluxo = tk.Frame(self.notebook, bg=T.CREAM)
        self.aba_lanc = tk.Frame(self.notebook, bg=T.CREAM)
        self.aba_contas = tk.Frame(self.notebook, bg=T.CREAM)
        self.aba_abc = tk.Frame(self.notebook, bg=T.CREAM)
        self.notebook.add(self.aba_dre, text="DRE")
        self.notebook.add(self.aba_fluxo, text="Fluxo de Caixa")
        self.notebook.add(self.aba_lanc, text="Lançamentos")
        self.notebook.add(self.aba_contas, text="Contas a pagar/receber")
        self.notebook.add(self.aba_abc, text="Curva ABC")
        self._montar_dre()
        self._montar_fluxo()
        self._montar_lancamentos()
        self._montar_contas()
        self._montar_abc()
        self._atualizar_tudo()

    def _periodo(self):
        inicio = self.inicio.get().strip()
        fim = self.fim.get().strip()
        if len(inicio) != 10 or len(fim) != 10:
            raise ValueError("Use datas no formato AAAA-MM-DD.")
        return inicio, fim

    def _atualizar_tudo(self):
        try:
            inicio, fim = self._periodo()
        except ValueError as exc:
            erro(self, exc)
            return
        self._atualizar_dre(inicio, fim)
        self._atualizar_fluxo(inicio, fim)
        self._atualizar_lancamentos()
        self._atualizar_contas()
        self._atualizar_abc(inicio, fim)

    # -- DRE ---------------------------------------------------------------
    def _montar_dre(self):
        self.lbl_dre = {}
        for chave, rotulo in [
                ("receitas", "Receitas"), ("cmv", "CMV (custo das vendas)"),
                ("despesas", "Despesas"), ("resultado", "Resultado"),
                ("margem_pct", "Margem")]:
            linha = tk.Frame(self.aba_dre, bg=T.CREAM)
            linha.pack(fill="x", padx=16, pady=4)
            tk.Label(linha, text=rotulo, bg=T.CREAM, fg=T.TEXT,
                     font=T.FONT_BODY, width=28, anchor="w").pack(side="left")
            valor = tk.Label(linha, text="", bg=T.CREAM, fg=T.BROWN,
                             font=T.FONT_BODY_BOLD)
            valor.pack(side="left")
            self.lbl_dre[chave] = valor
        tk.Label(self.aba_dre,
                 text="Receitas = vendas concluídas no período. "
                      "Despesas = lançamentos de despesa (exceto "
                      "movimentações de caixa).",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_SMALL,
                 wraplength=700, justify="left").pack(
                     anchor="w", padx=16, pady=12)

    def _atualizar_dre(self, inicio, fim):
        dados = services.dre(self.conn, inicio, fim)
        self.lbl_dre["receitas"].config(text=brl(dados["receitas"]))
        self.lbl_dre["cmv"].config(text=brl(dados["cmv"]))
        self.lbl_dre["despesas"].config(text=brl(dados["despesas"]))
        cor = T.GREEN if dados["resultado"] >= 0 else T.RED
        self.lbl_dre["resultado"].config(text=brl(dados["resultado"]), fg=cor)
        self.lbl_dre["margem_pct"].config(text=f"{dados['margem_pct']:.1f}%")

    # -- fluxo de caixa -------------------------------------------------------
    def _montar_fluxo(self):
        resumo = tk.Frame(self.aba_fluxo, bg=T.CREAM)
        resumo.pack(fill="x", padx=16, pady=10)
        tk.Label(resumo, text="Previsto (por vencimento):", bg=T.CREAM,
                 fg=T.TEXT, font=T.FONT_BODY).pack(side="left")
        self.lbl_previsto = tk.Label(resumo, text="", bg=T.CREAM, fg=T.BROWN,
                                     font=T.FONT_BODY_BOLD)
        self.lbl_previsto.pack(side="left", padx=(4, 24))
        tk.Label(resumo, text="Realizado (por pagamento):", bg=T.CREAM,
                 fg=T.TEXT, font=T.FONT_BODY).pack(side="left")
        self.lbl_realizado = tk.Label(resumo, text="", bg=T.CREAM, fg=T.BROWN,
                                      font=T.FONT_BODY_BOLD)
        self.lbl_realizado.pack(side="left", padx=(4, 0))

        listas = tk.Frame(self.aba_fluxo, bg=T.CREAM)
        listas.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        colunas = [("data", "Vencimento", 110, "w"),
                   ("descricao", "Descrição", 300, "w"),
                   ("valor", "Valor", 110, "e")]
        tk.Label(listas, text="Entradas", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_SUBTITLE).pack(anchor="w")
        self.tabela_entradas = Tabela(listas, colunas, altura=7)
        self.tabela_entradas.pack(fill="both", expand=True)
        tk.Label(listas, text="Saídas", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_SUBTITLE).pack(anchor="w", pady=(8, 0))
        self.tabela_saidas = Tabela(listas, colunas, altura=7)
        self.tabela_saidas.pack(fill="both", expand=True)
        tk.Button(listas, text="Exportar CSV (entradas/saídas)",
                  command=self._exportar_fluxo, font=T.FONT_BUTTON,
                  bg=T.WHITE, fg=T.BROWN, padx=12, pady=5).pack(
                      anchor="e", pady=(8, 0))

    def _atualizar_fluxo(self, inicio, fim):
        fluxo = services.cash_flow(self.conn, inicio, fim)
        self.lbl_previsto.config(text=brl(fluxo["previsto"]))
        self.lbl_realizado.config(text=brl(fluxo["realizado"]))
        self.tabela_entradas.limpar()
        for e in fluxo["entradas"]:
            self.tabela_entradas.adicionar(
                (e["due_date"], e["description"], brl(e["amount"])))
        self.tabela_saidas.limpar()
        for s in fluxo["saidas"]:
            self.tabela_saidas.adicionar(
                (s["due_date"], s["description"], brl(s["amount"])))
        self._fluxo_atual = fluxo

    def _exportar_fluxo(self):
        fluxo = getattr(self, "_fluxo_atual", {"entradas": [], "saidas": []})
        linhas = [("ENTRADA", e["due_date"], e["description"], e["amount"])
                  for e in fluxo["entradas"]]
        linhas += [("SAÍDA", s["due_date"], s["description"], s["amount"])
                   for s in fluxo["saidas"]]
        exportar_csv(self, "Exportar fluxo de caixa",
                     ["Tipo", "Vencimento", "Descrição", "Valor"], linhas)

    # -- lançamentos ------------------------------------------------------------
    def _montar_lancamentos(self):
        self.tabela_lanc = Tabela(self.aba_lanc, [
            ("id", "ID", 50, "e"), ("tipo", "Tipo", 80, "w"),
            ("categoria", "Categoria", 130, "w"),
            ("descricao", "Descrição", 300, "w"),
            ("valor", "Valor", 110, "e"), ("vencimento", "Vencimento", 110, "w"),
            ("pago", "Pago em", 110, "w")], altura=16)
        self.tabela_lanc.pack(fill="both", expand=True, padx=16, pady=10)
        botoes = tk.Frame(self.aba_lanc, bg=T.CREAM)
        botoes.pack(fill="x", padx=16, pady=(0, 10))
        tk.Button(botoes, text="Novo lançamento", command=self._novo_lancamento,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=14, pady=6).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Exportar CSV", command=self._exportar_lanc,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=14, pady=6).pack(side="left")

    def _atualizar_lancamentos(self):
        linhas = self.conn.execute(
            "SELECT * FROM finance_entries ORDER BY id DESC LIMIT 200"
        ).fetchall()
        self.tabela_lanc.limpar()
        for e in linhas:
            self.tabela_lanc.adicionar((
                e["id"], e["type"], e["category"] or "", e["description"] or "",
                brl(e["amount"]), e["due_date"] or "", e["paid_date"] or ""))
        self._lanc_atual = linhas

    def _novo_lancamento(self):
        try:
            services.require_permission(self.user, "financeiro.lancar")
        except PermissionError as exc:
            erro(self, exc)
            return
        janela = modal(self, "Novo lançamento", 460, 380)
        tipo_var = tk.StringVar(value="despesa")
        tk.Label(janela, text="Tipo:", bg=T.CREAM, fg=T.TEXT,
                 font=T.FONT_BODY_BOLD).pack(anchor="w", padx=16, pady=(12, 0))
        tipo_frame = tk.Frame(janela, bg=T.CREAM)
        tipo_frame.pack(anchor="w", padx=16)
        for valor, rotulo in (("receita", "Receita"), ("despesa", "Despesa")):
            tk.Radiobutton(tipo_frame, text=rotulo, variable=tipo_var,
                           value=valor, bg=T.CREAM, fg=T.TEXT,
                           font=T.FONT_BODY).pack(side="left", padx=(0, 12))
        categoria = linha_campo(janela, "Categoria")
        descricao = linha_campo(janela, "Descrição")
        valor_e = linha_campo(janela, "Valor (R$)")
        vencimento = linha_campo(janela, "Vencimento (AAAA-MM-DD)")
        vencimento.insert(0, hoje())

        def _salvar():
            try:
                valor = parse_brl(valor_e.get())
            except ValueError as exc:
                erro(janela, exc)
                return
            try:
                services.add_finance_entry(
                    self.conn, self.user, tipo_var.get(),
                    categoria.get().strip() or "Geral",
                    descricao.get().strip(), valor,
                    due_date=vencimento.get().strip() or None)
            except (ValueError, PermissionError) as exc:
                erro(janela, exc)
                return
            janela.destroy()
            info(self, "Lançamento criado.")
            self._atualizar_tudo()

        rodape = tk.Frame(janela, bg=T.CREAM)
        rodape.pack(fill="x", padx=16, pady=(14, 0))
        tk.Button(rodape, text="Cancelar", command=janela.destroy,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=14, pady=6).pack(side="right", padx=4)
        tk.Button(rodape, text="Salvar", command=_salvar,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=14, pady=6).pack(side="right", padx=4)

    def _exportar_lanc(self):
        linhas = [(e["id"], e["type"], e["category"], e["description"],
                    e["amount"], e["due_date"], e["paid_date"])
                   for e in getattr(self, "_lanc_atual", [])]
        exportar_csv(self, "Exportar lançamentos",
                     ["ID", "Tipo", "Categoria", "Descrição", "Valor",
                      "Vencimento", "Pago em"], linhas)

    # -- curva ABC -------------------------------------------------------------
    def _montar_abc(self):
        tk.Label(self.aba_abc,
                 text="Curva ABC por receita no período: A até 80% da receita"
                      " acumulada, B até 95%, C o restante.",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_SMALL,
                 wraplength=700, justify="left").pack(
                     anchor="w", padx=16, pady=(10, 4))
        self.tabela_abc = Tabela(self.aba_abc, [
            ("produto", "Produto", 300, "w"),
            ("qtd", "Qtd", 90, "e"), ("total", "Receita", 120, "e"),
            ("pct", "% receita", 90, "e"),
            ("acum", "% acumulado", 110, "e"),
            ("classe", "Classe", 70, "w")], altura=16)
        self.tabela_abc.pack(fill="both", expand=True, padx=16, pady=4)
        tk.Button(self.aba_abc, text="Exportar CSV (curva ABC)",
                  command=self._exportar_abc, font=T.FONT_BUTTON,
                  bg=T.WHITE, fg=T.BROWN, padx=12, pady=5).pack(
                      anchor="e", padx=16, pady=(0, 10))

    def _atualizar_abc(self, inicio, fim):
        self.tabela_abc.limpar()
        self._abc_atual = services.curva_abc(self.conn, inicio, fim)
        for item in self._abc_atual:
            self.tabela_abc.adicionar((
                item["product_name"], f"{item['qty']:g}",
                brl(item["total"]), f"{item['pct_receita']:.1f}%",
                f"{item['pct_acumulado']:.1f}%", item["classe"]))

    def _exportar_abc(self):
        linhas = [(i["product_name"], i["qty"], i["total"],
                    i["pct_receita"], i["pct_acumulado"], i["classe"])
                   for i in getattr(self, "_abc_atual", [])]
        exportar_csv(self, "Exportar curva ABC",
                     ["Produto", "Qtd", "Receita", "% receita",
                      "% acumulado", "Classe"], linhas)

    # -- contas a pagar/receber ---------------------------------------------------
    def _montar_contas(self):
        self.tabela_contas = Tabela(self.aba_contas, [
            ("id", "ID", 50, "e"), ("tipo", "Tipo", 80, "w"),
            ("descricao", "Descrição", 320, "w"),
            ("valor", "Valor", 110, "e"), ("vencimento", "Vencimento", 110, "w")],
            altura=16)
        self.tabela_contas.pack(fill="both", expand=True, padx=16, pady=10)
        botoes = tk.Frame(self.aba_contas, bg=T.CREAM)
        botoes.pack(fill="x", padx=16, pady=(0, 10))
        tk.Button(botoes, text="Dar baixa (marcar como pago)",
                  command=self._dar_baixa, font=T.FONT_BUTTON, bg=T.GOLD,
                  fg=T.BROWN_DARK, padx=14, pady=6).pack(side="left")
        tk.Label(botoes, text="Mostra apenas lançamentos com paid_date vazio.",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_SMALL).pack(
                     side="left", padx=12)

    def _atualizar_contas(self):
        linhas = self.conn.execute(
            "SELECT * FROM finance_entries WHERE paid_date IS NULL"
            " ORDER BY due_date, id").fetchall()
        self.tabela_contas.limpar()
        for e in linhas:
            self.tabela_contas.adicionar((
                e["id"], e["type"], e["description"] or "", brl(e["amount"]),
                e["due_date"] or ""))
        self._contas_atual = linhas

    def _dar_baixa(self):
        sel = self.tabela_contas.selecionado()
        if sel is None:
            aviso(self, "Selecione um lançamento.")
            return
        try:
            services.require_permission(self.user, "financeiro.lancar")
        except PermissionError as exc:
            erro(self, exc)
            return
        if confirmar(self, f"Dar baixa no lançamento #{sel[0]} "
                           f"({sel[2]}) de {sel[3]}?", "Dar baixa"):
            self.conn.execute(
                "UPDATE finance_entries SET paid_date = ? WHERE id = ?",
                (hoje(), sel[0]))
            self.conn.commit()
            self._atualizar_tudo()
