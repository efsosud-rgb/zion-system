"""Fidelidade e promoções do Zion System.

Três blocos numa só tela:
- configuração da fidelidade (pontos por real gasto e valor do resgate);
- promoções (desconto % por produto ou categoria, com vigência);
- saldo e extrato de pontos por cliente.

As regras vivem em ``zion/services.py``; aqui só há formulário e tabela.
A promoção vigente é aplicada sozinha no PDV; o resgate de pontos também
é feito no PDV, na hora de fechar a venda com cliente.
"""

import tkinter as tk
from tkinter import ttk

from zion import services
from zion import theme as T
from zion.db import hoje
from zion.ui.widgets import (Tabela, aviso, brl, erro, info, linha_campo,
                             modal, parse_brl, parse_numero, perguntar_texto,
                             tratar_erro)


class FidelidadeFrame(tk.Frame):
    """Tela de fidelidade e promoções."""

    def __init__(self, parent, conn, user, settings, app=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self.cliente_id = None
        self._montar()

    # -- construção ------------------------------------------------------
    def _montar(self):
        tk.Label(self, text="Fidelidade e promoções", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_TITLE).pack(anchor="w", padx=16, pady=(14, 4))
        tk.Label(self, text="Pontos por compra, resgate como desconto e"
                            " promoções aplicadas sozinhas no PDV.",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_BODY).pack(
                     anchor="w", padx=16, pady=(0, 10))

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.aba_config = tk.Frame(self.notebook, bg=T.CREAM)
        self.aba_promos = tk.Frame(self.notebook, bg=T.CREAM)
        self.aba_pontos = tk.Frame(self.notebook, bg=T.CREAM)
        self.notebook.add(self.aba_config, text="Fidelidade")
        self.notebook.add(self.aba_promos, text="Promoções")
        self.notebook.add(self.aba_pontos, text="Pontos do cliente")
        self._montar_config()
        self._montar_promos()
        self._montar_pontos()

    # -- aba fidelidade ----------------------------------------------------
    def _montar_config(self):
        cfg = services.get_loyalty_config(self.conn)
        tk.Label(self.aba_config,
                 text="Como o cliente ganha e resgata pontos:",
                 bg=T.CREAM, fg=T.BROWN, font=T.FONT_SUBTITLE).pack(
                     anchor="w", padx=16, pady=(12, 4))
        self.cfg_ativo = tk.BooleanVar(value=cfg["enabled"])
        tk.Checkbutton(self.aba_config, text="Fidelidade ativa",
                       variable=self.cfg_ativo, bg=T.CREAM, fg=T.TEXT,
                       font=T.FONT_BODY).pack(anchor="w", padx=16)
        self.campo_reais = linha_campo(self.aba_config,
                                       "Reais por ponto (R$)")
        self.campo_reais.insert(0, f"{cfg['reais_por_ponto']:.2f}".replace(".", ","))
        self.campo_faixa = linha_campo(self.aba_config,
                                       "Pontos por faixa")
        self.campo_faixa.insert(0, str(cfg["pontos_por_faixa"]))
        self.campo_bloco = linha_campo(self.aba_config,
                                       "Pontos para resgatar")
        self.campo_bloco.insert(0, str(cfg["pontos_para_resgate"]))
        self.campo_valor = linha_campo(self.aba_config,
                                       "Valor do resgate (R$)")
        self.campo_valor.insert(0, f"{cfg['valor_resgate']:.2f}".replace(".", ","))
        tk.Label(self.aba_config,
                 text="Exemplo com os valores acima: a cada R$ 10,00 em compras"
                      " o cliente ganha 1 ponto; com 100 pontos ele resgata"
                      " R$ 5,00 de desconto. Só valem blocos completos — o"
                      " resto fica com o cliente.",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_SMALL,
                 wraplength=640, justify="left").pack(
                     anchor="w", padx=16, pady=(6, 10))
        tk.Button(self.aba_config, text="Salvar configuração",
                  command=self._salvar_config, font=T.FONT_BUTTON,
                  bg=T.GOLD, fg=T.BROWN_DARK, padx=14, pady=6).pack(
                      anchor="w", padx=16)

    def _salvar_config(self):
        try:
            dados = {
                "enabled": self.cfg_ativo.get(),
                "reais_por_ponto": parse_brl(self.campo_reais.get()),
                "pontos_por_faixa": int(parse_numero(
                    self.campo_faixa.get(), "Pontos por faixa")),
                "pontos_para_resgate": int(parse_numero(
                    self.campo_bloco.get(), "Pontos para resgate")),
                "valor_resgate": parse_brl(self.campo_valor.get()),
            }
            services.set_loyalty_config(self.conn, self.user, dados)
        except (ValueError, PermissionError) as exc:
            tratar_erro(self, exc)
            return
        info(self, "Configuração de fidelidade salva.")

    # -- aba promoções -------------------------------------------------------
    def _montar_promos(self):
        self.tabela_promos = Tabela(self.aba_promos, [
            ("id", "ID", 50, "e"), ("nome", "Promoção", 240, "w"),
            ("escopo", "Vale para", 240, "w"),
            ("desconto", "Desconto", 90, "e"),
            ("vigencia", "Vigência", 200, "w"),
            ("ativa", "Ativa", 60, "w")], altura=14)
        self.tabela_promos.pack(fill="both", expand=True, padx=16, pady=10)
        botoes = tk.Frame(self.aba_promos, bg=T.CREAM)
        botoes.pack(fill="x", padx=16, pady=(0, 10))
        tk.Button(botoes, text="Nova promoção", command=self._nova_promocao,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=14, pady=6).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Desativar selecionada",
                  command=self._desativar_promocao, font=T.FONT_BUTTON,
                  bg=T.WHITE, fg=T.RED, padx=14, pady=6).pack(side="left")
        tk.Button(botoes, text="Atualizar", command=self._atualizar_promos,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=14, pady=6).pack(side="left", padx=(6, 0))
        self._atualizar_promos()

    def _atualizar_promos(self):
        self.tabela_promos.limpar()
        for p in services.listar_promocoes(self.conn):
            if p["product_id"] is not None:
                produto = self.conn.execute(
                    "SELECT name FROM products WHERE id = ?",
                    (p["product_id"],)).fetchone()
                escopo = f"Produto: {produto['name']}" if produto else f"Produto #{p['product_id']}"
            else:
                escopo = f"Categoria: {p['category']}"
            self.tabela_promos.adicionar((
                p["id"], p["name"], escopo, f"{p['discount_pct']:g}%",
                f"{p['start_date']} a {p['end_date']}",
                "Sim" if p["active"] else "Não"))
        self._promos_atual = services.listar_promocoes(self.conn)

    def _nova_promocao(self):
        try:
            services.require_permission(self.user, "produto.editar")
        except PermissionError as exc:
            tratar_erro(self, exc)
            return
        janela = modal(self, "Nova promoção", 500, 430)
        nome = linha_campo(janela, "Nome da promoção")
        tipo_var = tk.StringVar(value="categoria")
        tk.Label(janela, text="Vale para:", bg=T.CREAM, fg=T.TEXT,
                 font=T.FONT_BODY_BOLD).pack(anchor="w", padx=16, pady=(10, 0))
        tipo_frame = tk.Frame(janela, bg=T.CREAM)
        tipo_frame.pack(anchor="w", padx=16)
        for valor, rotulo in (("categoria", "Categoria"),
                              ("produto", "Produto")):
            tk.Radiobutton(tipo_frame, text=rotulo, variable=tipo_var,
                           value=valor, bg=T.CREAM, fg=T.TEXT,
                           font=T.FONT_BODY).pack(side="left", padx=(0, 12))
        alvo = linha_campo(janela, "Categoria ou ID do produto")
        desconto = linha_campo(janela, "Desconto (%)")
        inicio = linha_campo(janela, "Início (AAAA-MM-DD)")
        inicio.insert(0, hoje())
        fim = linha_campo(janela, "Fim (AAAA-MM-DD)")
        fim.insert(0, hoje())

        def _salvar():
            try:
                dados = {
                    "name": nome.get().strip(),
                    "discount_pct": parse_numero(desconto.get(), "Desconto"),
                    "start_date": inicio.get().strip(),
                    "end_date": fim.get().strip(),
                }
                if tipo_var.get() == "produto":
                    dados["product_id"] = int(parse_numero(
                        alvo.get(), "ID do produto"))
                else:
                    dados["category"] = alvo.get().strip()
                services.create_promotion(self.conn, self.user, dados)
            except (ValueError, PermissionError) as exc:
                tratar_erro(janela, exc)
                return
            janela.destroy()
            info(self, "Promoção criada — já vale no PDV dentro da vigência.")
            self._atualizar_promos()

        rodape = tk.Frame(janela, bg=T.CREAM)
        rodape.pack(fill="x", padx=16, pady=(14, 0))
        tk.Button(rodape, text="Cancelar", command=janela.destroy,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=14, pady=6).pack(side="right", padx=4)
        tk.Button(rodape, text="Salvar", command=_salvar,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=14, pady=6).pack(side="right", padx=4)

    def _desativar_promocao(self):
        sel = self.tabela_promos.selecionado()
        if sel is None:
            aviso(self, "Selecione uma promoção.")
            return
        try:
            services.desativar_promocao(self.conn, self.user, int(sel[0]))
        except (ValueError, PermissionError) as exc:
            tratar_erro(self, exc)
            return
        info(self, "Promoção desativada.")
        self._atualizar_promos()

    # -- aba pontos do cliente -------------------------------------------------
    def _montar_pontos(self):
        topo = tk.Frame(self.aba_pontos, bg=T.CREAM)
        topo.pack(fill="x", padx=16, pady=(12, 4))
        tk.Button(topo, text="Buscar cliente", command=self._buscar_cliente,
                  font=T.FONT_BUTTON, bg=T.BROWN, fg=T.WHITE,
                  padx=14, pady=6).pack(side="left")
        self.lbl_saldo = tk.Label(topo, text="Nenhum cliente selecionado.",
                                  bg=T.CREAM, fg=T.BROWN,
                                  font=T.FONT_SUBTITLE)
        self.lbl_saldo.pack(side="left", padx=12)
        self.tabela_extrato = Tabela(self.aba_pontos, [
            ("data", "Data", 170, "w"), ("pontos", "Pontos", 90, "e"),
            ("motivo", "Motivo", 420, "w")], altura=14)
        self.tabela_extrato.pack(fill="both", expand=True, padx=16, pady=10)

    def _buscar_cliente(self):
        termo = perguntar_texto(self, "Buscar cliente", "Nome do cliente:")
        if termo is None:
            return
        clientes = self.conn.execute(
            "SELECT * FROM customers WHERE active = 1 AND name LIKE ?"
            " ORDER BY name", (f"%{termo}%",)).fetchall()
        if not clientes:
            aviso(self, "Cliente não encontrado.")
            return
        from zion.ui.widgets import escolher_lista

        opcoes = [(f"{c['name']} — limite {brl(c['credit_limit'])}", dict(c))
                  for c in clientes]
        escolhido = escolher_lista(self, "Escolha o cliente", opcoes)
        if escolhido is None:
            return
        self.cliente_id = escolhido["id"]
        saldo = services.saldo_pontos(self.conn, self.cliente_id)
        _usados, valor = services.valor_resgate_pontos(
            self.conn, self.cliente_id, saldo)
        self.lbl_saldo.config(
            text=f"{escolhido['name']} — saldo: {saldo} ponto(s)"
                 f" ({brl(valor)} em resgate)")
        self.tabela_extrato.limpar()
        for mov in services.extrato_pontos(self.conn, self.cliente_id):
            sinal = "+" if mov["points"] > 0 else ""
            self.tabela_extrato.adicionar((
                mov["created_at"], f"{sinal}{mov['points']}",
                mov["reason"] or ""))
