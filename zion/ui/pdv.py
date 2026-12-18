"""Frente de loja (PDV) do Zion System — a tela mais importante.

Esquerda: busca + lista de itens da venda. Direita: totais + pagamento.
Atalhos: F3 remove item, F4 altera quantidade, F5 altera preço, F6 desconto,
F8 cancela a venda, F9 finaliza. O App despacha as teclas para cá quando o
PDV é a tela ativa (métodos ``tecla_f3`` ... ``tecla_f9``).

Regras aplicadas aqui: caixa aberto obrigatório; preço diferente exige
``preco.alterar``; desconto acima de 10% exige ``desconto.alto``; fiado exige
cliente; TEF para débito/crédito quando o provedor não é 'manual'; NFC-e de
demonstração opcional após a venda.
"""

import tkinter as tk
from tkinter import messagebox

from zion import config, nfce, observability, services
from zion import theme as T
from zion.db import agora, hoje
from zion.hardware import get_printer, get_scale, get_tef_provider
from zion.hardware.printer import format_receipt
from zion.ui.widgets import (Tabela, aviso, brl, confirmar, escolher_lista,
                             erro, info, modal, parse_numero, perguntar_numero,
                             perguntar_texto)

METODOS = [
    ("dinheiro", "Dinheiro"),
    ("pix", "Pix"),
    ("debito", "Débito"),
    ("credito", "Crédito"),
    ("fiado", "Fiado"),
]

PESOS_RAPIDOS = [0.25, 0.5, 1.0, 2.5, 5.0, 10.0]


class PDVFrame(tk.Frame):
    """Frente de loja."""

    def __init__(self, parent, conn, user, settings, app=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self.itens = []        # dicts: product_id, name, qty, unit_price, bulk, unit
        self.pagamentos = []   # dicts: method, amount
        self.desconto_pct = 0.0
        self.cliente_id = None
        self.cliente_nome = ""
        self.resgate_pontos = 0
        self.resgate_valor = 0.0
        self._montar()
        self._atualizar_totais()
        self._verificar_caixa()
        self.busca.focus_set()

    # -- construção ------------------------------------------------------
    def _montar(self):
        topo = tk.Frame(self, bg=T.CREAM)
        topo.pack(fill="x", padx=16, pady=(12, 0))
        tk.Label(topo, text="PDV — Frente de loja", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_TITLE).pack(side="left")
        self.aviso_caixa = tk.Label(topo, text="", bg=T.CREAM, fg=T.RED,
                                    font=T.FONT_BODY_BOLD)
        self.aviso_caixa.pack(side="right")
        self.btn_abrir_caixa = tk.Button(
            topo, text="Abrir caixa", command=self._ir_para_caixa,
            font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK, padx=12, pady=4)
        self.btn_abrir_caixa.pack(side="right", padx=(0, 8))
        self.btn_abrir_caixa.pack_forget()

        corpo = tk.Frame(self, bg=T.CREAM)
        corpo.pack(fill="both", expand=True, padx=16, pady=10)

        # -- esquerda: busca + itens --------------------------------------
        esquerda = tk.Frame(corpo, bg=T.CREAM)
        esquerda.pack(side="left", fill="both", expand=True, padx=(0, 8))

        busca_frame = tk.Frame(esquerda, bg=T.CREAM)
        busca_frame.pack(fill="x", pady=(0, 8))
        tk.Label(busca_frame, text="Buscar produto (nome ou código):",
                 bg=T.CREAM, fg=T.TEXT, font=T.FONT_BODY_BOLD).pack(
                     side="left")
        self.busca = tk.Entry(busca_frame, font=("Segoe UI", 13))
        self.busca.pack(side="left", fill="x", expand=True, padx=(8, 0),
                        ipady=5)
        self.busca.bind("<Return>", lambda _e: self._buscar_e_adicionar())

        self.tabela_itens = Tabela(
            esquerda,
            [("produto", "Produto", 300, "w"),
             ("qtd", "Qtd", 90, "e"),
             ("preco", "Preço unit.", 120, "e"),
             ("total", "Total", 120, "e")],
            altura=16)
        self.tabela_itens.pack(fill="both", expand=True)

        botoes_itens = tk.Frame(esquerda, bg=T.CREAM)
        botoes_itens.pack(fill="x", pady=(8, 0))
        for texto, comando in [
                ("Remover item (F3)", self.tecla_f3),
                ("Qtd (F4)", self.tecla_f4),
                ("Preço (F5)", self.tecla_f5),
                ("Desconto (F6)", self.tecla_f6)]:
            tk.Button(botoes_itens, text=texto, command=comando,
                      font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                      activebackground=T.CREAM_DARK,
                      padx=10, pady=6).pack(side="left", padx=(0, 6))

        # -- direita: totais + pagamento -----------------------------------
        direita = tk.Frame(corpo, bg=T.WHITE,
                           highlightbackground=T.GREY_BORDER,
                           highlightthickness=1, width=340)
        direita.pack(side="right", fill="y", padx=(8, 0))
        direita.pack_propagate(False)

        tk.Label(direita, text="Totais", bg=T.WHITE, fg=T.BROWN,
                 font=T.FONT_SUBTITLE).pack(anchor="w", padx=14, pady=(12, 4))
        self.lbl_subtotal = tk.Label(direita, text="", bg=T.WHITE, fg=T.TEXT,
                                     font=T.FONT_BODY, anchor="w")
        self.lbl_subtotal.pack(fill="x", padx=14)
        self.lbl_desconto = tk.Label(direita, text="", bg=T.WHITE, fg=T.TEXT,
                                     font=T.FONT_BODY, anchor="w")
        self.lbl_desconto.pack(fill="x", padx=14)
        self.lbl_promo = tk.Label(direita, text="", bg=T.WHITE, fg=T.GREEN,
                                  font=T.FONT_BODY, anchor="w")
        self.lbl_promo.pack(fill="x", padx=14)
        self.lbl_fidelidade = tk.Label(direita, text="", bg=T.WHITE,
                                       fg=T.GOLD_DARK, font=T.FONT_BODY,
                                       anchor="w")
        self.lbl_fidelidade.pack(fill="x", padx=14)
        self.lbl_total = tk.Label(direita, text="R$ 0,00", bg=T.WHITE,
                                  fg=T.GOLD_DARK, font=("Segoe UI", 26, "bold"),
                                  anchor="w")
        self.lbl_total.pack(fill="x", padx=14, pady=(4, 8))

        tk.Label(direita, text="Cliente (opcional — obrigatório p/ fiado)",
                 bg=T.WHITE, fg=T.TEXT_MUTED, font=T.FONT_SMALL_BOLD,
                 anchor="w").pack(fill="x", padx=14)
        cliente_frame = tk.Frame(direita, bg=T.WHITE)
        cliente_frame.pack(fill="x", padx=14, pady=(2, 8))
        self.lbl_cliente = tk.Label(cliente_frame, text="Sem cliente",
                                    bg=T.WHITE, fg=T.TEXT, font=T.FONT_BODY,
                                    anchor="w")
        self.lbl_cliente.pack(side="left", fill="x", expand=True)
        tk.Button(cliente_frame, text="Buscar", command=self._buscar_cliente,
                  font=T.FONT_SMALL_BOLD, bg=T.CREAM_DARK,
                  fg=T.BROWN).pack(side="right")
        tk.Button(cliente_frame, text="Resgatar pontos",
                  command=self._resgatar_pontos, font=T.FONT_SMALL_BOLD,
                  bg=T.GOLD, fg=T.BROWN_DARK).pack(side="right", padx=(0, 4))

        tk.Label(direita, text="Pagamento", bg=T.WHITE, fg=T.BROWN,
                 font=T.FONT_SUBTITLE).pack(anchor="w", padx=14, pady=(4, 4))
        pgto_frame = tk.Frame(direita, bg=T.WHITE)
        pgto_frame.pack(fill="x", padx=14)
        for metodo, rotulo in METODOS:
            tk.Button(pgto_frame, text=rotulo,
                      command=lambda m=metodo: self._adicionar_pagamento(m),
                      font=T.FONT_BUTTON, bg=T.CREAM, fg=T.BROWN,
                      padx=8, pady=5).pack(side="left", padx=(0, 4), pady=2)

        self.lista_pgto = tk.Listbox(direita, font=T.FONT_BODY, height=5,
                                     bg=T.WHITE, fg=T.TEXT)
        self.lista_pgto.pack(fill="x", padx=14, pady=(6, 2))
        tk.Button(direita, text="Remover pagamento selecionado",
                  command=self._remover_pagamento, font=T.FONT_SMALL,
                  bg=T.WHITE, fg=T.RED).pack(anchor="e", padx=14)

        self.lbl_falta = tk.Label(direita, text="", bg=T.WHITE, fg=T.RED,
                                  font=("Segoe UI", 13, "bold"), anchor="w")
        self.lbl_falta.pack(fill="x", padx=14, pady=(8, 4))

        botoes_finais = tk.Frame(direita, bg=T.WHITE)
        botoes_finais.pack(fill="x", padx=14, pady=(6, 14))
        tk.Button(botoes_finais, text="Finalizar venda (F9)",
                  command=self.tecla_f9, font=("Segoe UI", 13, "bold"),
                  bg=T.GOLD, fg=T.BROWN_DARK, activebackground=T.GOLD_DARK,
                  padx=10, pady=9).pack(fill="x", pady=(0, 6))
        tk.Button(botoes_finais, text="Cancelar venda (F8)",
                  command=self.tecla_f8, font=T.FONT_BUTTON, bg=T.WHITE,
                  fg=T.RED, activebackground=T.CREAM_DARK,
                  padx=10, pady=7).pack(fill="x")

    # -- caixa -------------------------------------------------------------
    def _verificar_caixa(self):
        caixa = services.get_open_cash_register(self.conn)
        if caixa is None:
            self.aviso_caixa.config(
                text="Sem caixa aberto — abra o caixa para vender.")
            self.btn_abrir_caixa.pack(side="right", padx=(0, 8))
        else:
            self.aviso_caixa.config(
                text=f"Caixa #{caixa['id']} aberto desde {caixa['opened_at']}")
            self.btn_abrir_caixa.pack_forget()

    def _ir_para_caixa(self):
        if self.app is not None:
            self.app.show("caixa")

    # -- busca e itens -------------------------------------------------------
    def _buscar_e_adicionar(self):
        termo = self.busca.get().strip()
        resultados = services.search_products(self.conn, termo)
        self.busca.delete(0, tk.END)
        if not resultados:
            aviso(self, "Produto não encontrado.")
            self.busca.focus_set()
            return
        if len(resultados) == 1:
            self._adicionar_produto(resultados[0])
            return
        opcoes = [(f"{p['name']} — {brl(p['sale_price'])}"
                   f" (estoque: {p['stock']:g})", p) for p in resultados]
        escolhido = escolher_lista(self, "Escolha o produto", opcoes,
                                   "Nenhum produto encontrado.")
        if escolhido is not None:
            self._adicionar_produto(escolhido)
        self.busca.focus_set()

    def _adicionar_produto(self, produto):
        if produto.get("bulk"):
            qtd = self._perguntar_qtd_granel(produto)
            if qtd is None:
                self.busca.focus_set()
                return
        else:
            qtd = 1.0
        if qtd > float(produto["stock"]) + 1e-9:
            erro(self, f"Estoque insuficiente para {produto['name']}: "
                       f"disponível {produto['stock']:g}, solicitado {qtd:g}.")
            self.busca.focus_set()
            return
        for item in self.itens:
            if (item["product_id"] == produto["id"]
                    and item["unit_price"] == produto["sale_price"]):
                item["qty"] = round(item["qty"] + qtd, 3)
                self._atualizar_totais()
                self.busca.focus_set()
                return
        self.itens.append({
            "product_id": produto["id"],
            "name": produto["name"],
            "qty": qtd,
            "unit_price": produto["sale_price"],
            "bulk": bool(produto.get("bulk")),
            "unit": produto.get("unit", "un"),
        })
        self._atualizar_totais()
        self.busca.focus_set()

    def _perguntar_qtd_granel(self, produto):
        """Pergunta a quantidade em kg: botões rápidos, campo livre e Pesar."""
        janela = modal(self, f"Quantidade — {produto['name']}", 460, 330)
        resultado = {"qtd": None}
        tk.Label(janela, text=f"{produto['name']} — {brl(produto['sale_price'])}/kg",
                 bg=T.CREAM, fg=T.BROWN, font=T.FONT_SUBTITLE).pack(
                     anchor="w", padx=16, pady=(14, 8))
        tk.Label(janela, text="Quantidade em kg:", bg=T.CREAM, fg=T.TEXT,
                 font=T.FONT_BODY).pack(anchor="w", padx=16)
        entrada = tk.Entry(janela, font=("Segoe UI", 14))
        entrada.pack(fill="x", padx=16, pady=(2, 8))
        entrada.insert(0, "1,000")
        entrada.focus_set()
        entrada.select_range(0, tk.END)

        rapidos = tk.Frame(janela, bg=T.CREAM)
        rapidos.pack(fill="x", padx=16)
        for peso in PESOS_RAPIDOS:
            rotulo = (f"{peso:g} kg" if peso >= 1 else f"{int(peso * 1000)} g")
            tk.Button(rapidos, text=rotulo, font=T.FONT_BUTTON,
                      bg=T.WHITE, fg=T.BROWN,
                      command=lambda p=peso: _definir(entrada, p)).pack(
                          side="left", padx=(0, 4), pady=2)

        def _pesar():
            try:
                balanca = get_scale(self.settings)
                peso = balanca.read_weight()
            except Exception as exc:  # balança indisponível
                erro(janela, f"Não foi possível ler a balança: {exc}")
                return
            if peso is None:
                erro(janela, "A balança não devolveu um peso.")
                return
            from zion.hardware.scale import SimulatedScale
            if isinstance(balanca, SimulatedScale):
                info(janela, "Balança em modo simulado — usando 1,0 kg "
                             "(demonstração).")
                peso = 1.0
            _definir(entrada, peso)

        tk.Button(janela, text="Pesar (ler balança)", command=_pesar,
                  font=T.FONT_BUTTON, bg=T.BROWN, fg=T.WHITE,
                  padx=10, pady=6).pack(pady=(10, 0))

        def _ok(_event=None):
            try:
                qtd = parse_numero(entrada.get(), "Quantidade")
            except ValueError as exc:
                erro(janela, exc)
                return
            if qtd <= 0:
                erro(janela, "A quantidade deve ser maior que zero.")
                return
            resultado["qtd"] = qtd
            janela.destroy()

        entrada.bind("<Return>", _ok)
        rodape = tk.Frame(janela, bg=T.CREAM)
        rodape.pack(fill="x", padx=16, pady=(14, 0))
        tk.Button(rodape, text="Cancelar", command=janela.destroy,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=14, pady=6).pack(side="right", padx=4)
        tk.Button(rodape, text="Adicionar", command=_ok,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=14, pady=6).pack(side="right", padx=4)
        janela.wait_window()
        return resultado["qtd"]

    # -- totais --------------------------------------------------------------
    def _subtotal(self):
        return round(sum(i["qty"] * i["unit_price"] for i in self.itens), 2)

    def _desconto_valor(self):
        return round(self._subtotal() * self.desconto_pct / 100.0, 2)

    def _desconto_promo(self):
        """Desconto de promoções vigentes nos itens (mesma regra do serviço)."""
        total = 0.0
        for item in self.itens:
            promo = services.promocao_para_item(
                self.conn, item["product_id"], item["qty"],
                item["unit_price"])
            total = round(total + promo["valor"], 2)
        return total

    def _total(self):
        return max(0.0, round(
            self._subtotal() - self._desconto_valor()
            - self._desconto_promo() - self.resgate_valor, 2))

    def _atualizar_totais(self):
        self.tabela_itens.limpar()
        for item in self.itens:
            qtd_txt = (f"{item['qty']:.3f}".rstrip("0").rstrip(".")
                       if item.get("bulk") else f"{item['qty']:g}")
            self.tabela_itens.adicionar((
                item["name"], qtd_txt,
                brl(item["unit_price"]),
                brl(round(item["qty"] * item["unit_price"], 2))))
        subtotal = self._subtotal()
        desconto = self._desconto_valor()
        promo = self._desconto_promo()
        total = self._total()
        self.lbl_subtotal.config(text=f"Subtotal: {brl(subtotal)}")
        self.lbl_desconto.config(
            text=f"Desconto ({self.desconto_pct:g}%): − {brl(desconto)}")
        self.lbl_promo.config(
            text=f"Promoções: − {brl(promo)}" if promo > 0 else "")
        self.lbl_fidelidade.config(
            text=f"Fidelidade ({self.resgate_pontos} pts):"
                 f" − {brl(self.resgate_valor)}"
            if self.resgate_valor > 0 else "")
        self.lbl_total.config(text=brl(total))
        pago = round(sum(p["amount"] for p in self.pagamentos), 2)
        self.lista_pgto.delete(0, tk.END)
        for pag in self.pagamentos:
            rotulo = dict(METODOS).get(pag["method"], pag["method"])
            self.lista_pgto.insert(tk.END, f"{rotulo} — {brl(pag['amount'])}")
        if pago < total - 0.009:
            self.lbl_falta.config(text=f"Falta {brl(total - pago)}",
                                  fg=T.RED)
        elif pago > total + 0.009:
            self.lbl_falta.config(text=f"Troco {brl(pago - total)}",
                                  fg=T.GREEN)
        else:
            self.lbl_falta.config(text="Pagamento completo", fg=T.GREEN)

    # -- cliente ---------------------------------------------------------------
    def _buscar_cliente(self):
        termo = perguntar_texto(self, "Buscar cliente",
                                "Nome do cliente:")
        if termo is None:
            return
        clientes = self.conn.execute(
            "SELECT * FROM customers WHERE active = 1 AND name LIKE ?"
            " ORDER BY name", (f"%{termo}%",)).fetchall()
        if not clientes:
            aviso(self, "Cliente não encontrado.")
            return
        opcoes = [(f"{c['name']} — limite {brl(c['credit_limit'])}", dict(c))
                  for c in clientes]
        escolhido = escolher_lista(self, "Escolha o cliente", opcoes)
        if escolhido is not None:
            self.cliente_id = escolhido["id"]
            self.cliente_nome = escolhido["name"]
            # Trocar de cliente zera um resgate anterior.
            self.resgate_pontos = 0
            self.resgate_valor = 0.0
            saldo = services.saldo_pontos(self.conn, self.cliente_id)
            _usados, valor = services.valor_resgate_pontos(
                self.conn, self.cliente_id, saldo)
            self.lbl_cliente.config(
                text=f"{escolhido['name']} — {saldo} ponto(s)"
                     f" ({brl(valor)} em resgate)")
            self._atualizar_totais()
        self.busca.focus_set()

    def _resgatar_pontos(self):
        """Converte pontos do cliente em desconto nesta venda."""
        if self.cliente_id is None:
            erro(self, "Informe um cliente antes de resgatar pontos.")
            return
        if not self.itens:
            aviso(self, "Adicione itens à venda antes de resgatar pontos.")
            return
        saldo = services.saldo_pontos(self.conn, self.cliente_id)
        if saldo <= 0:
            erro(self, "Este cliente não tem pontos para resgatar.")
            return
        pontos = perguntar_numero(self, "Resgatar pontos",
                                  f"Quantos pontos resgatar? (saldo: {saldo})",
                                  padrao=str(saldo))
        if pontos is None:
            self.busca.focus_set()
            return
        usados, valor = services.valor_resgate_pontos(
            self.conn, self.cliente_id, int(pontos))
        if valor <= 0:
            cfg = services.get_loyalty_config(self.conn)
            erro(self, "Pontos insuficientes para resgate: são necessários"
                       f" ao menos {cfg['pontos_para_resgate']} pontos.")
            return
        self.resgate_pontos = usados
        self.resgate_valor = valor
        self._atualizar_totais()
        self.busca.focus_set()

    # -- pagamento ---------------------------------------------------------------
    def _adicionar_pagamento(self, metodo):
        rotulo = dict(METODOS).get(metodo, metodo)
        if metodo == "fiado" and self.cliente_id is None:
            erro(self, "Venda fiada exige um cliente informado.")
            return
        falta = round(self._total()
                      - sum(p["amount"] for p in self.pagamentos), 2)
        valor = perguntar_numero(self, f"Pagamento — {rotulo}",
                                 f"Valor em {rotulo} (R$):",
                                 padrao=f"{max(falta, 0):.2f}".replace(".", ","))
        if valor is None:
            self.busca.focus_set()
            return
        self.pagamentos.append({"method": metodo, "amount": round(valor, 2)})
        self._atualizar_totais()
        self.busca.focus_set()

    def _remover_pagamento(self):
        sel = self.lista_pgto.curselection()
        if not sel:
            return
        del self.pagamentos[sel[0]]
        self._atualizar_totais()
        self.busca.focus_set()

    # -- teclas de item ------------------------------------------------------------
    def _item_selecionado(self):
        sel = self.tabela_itens.tree.selection()
        if not sel:
            aviso(self, "Selecione um item da venda primeiro.")
            return None
        return self.tabela_itens.tree.index(sel[0])

    def tecla_f3(self):
        """Remove o item selecionado."""
        indice = self._item_selecionado()
        if indice is None:
            return
        del self.itens[indice]
        self._atualizar_totais()
        self.busca.focus_set()

    def tecla_f4(self):
        """Altera a quantidade do item selecionado."""
        indice = self._item_selecionado()
        if indice is None:
            return
        item = self.itens[indice]
        nova = perguntar_numero(self, "Alterar quantidade",
                                f"Nova quantidade de {item['name']}:",
                                padrao=f"{item['qty']:g}".replace(".", ","))
        if nova is None:
            self.busca.focus_set()
            return
        if not item.get("bulk") and nova != int(nova):
            erro(self, "Este produto não permite quantidade fracionada.")
            return
        item["qty"] = round(nova, 3)
        self._atualizar_totais()
        self.busca.focus_set()

    def tecla_f5(self):
        """Altera o preço do item selecionado (exige preco.alterar)."""
        indice = self._item_selecionado()
        if indice is None:
            return
        try:
            services.require_permission(self.user, "preco.alterar")
        except PermissionError:
            erro(self, "Sem permissão para alterar preço.")
            return
        item = self.itens[indice]
        novo = perguntar_numero(self, "Alterar preço",
                                f"Novo preço unitário de {item['name']} (R$):",
                                padrao=f"{item['unit_price']:.2f}".replace(".", ","))
        if novo is None:
            self.busca.focus_set()
            return
        item["unit_price"] = round(novo, 2)
        self._atualizar_totais()
        self.busca.focus_set()

    def tecla_f6(self):
        """Aplica desconto % na venda (acima de 10% exige desconto.alto)."""
        if not self.itens:
            aviso(self, "A venda não tem itens.")
            return
        pct = perguntar_numero(self, "Desconto na venda",
                               "Desconto em % (0 a 100):",
                               padrao=f"{self.desconto_pct:g}".replace(".", ","))
        if pct is None:
            self.busca.focus_set()
            return
        if pct < 0 or pct > 100:
            erro(self, "O desconto deve estar entre 0% e 100%.")
            return
        if pct > 10:
            try:
                services.require_permission(self.user, "desconto.alto")
            except PermissionError:
                erro(self, "Sem permissão para desconto acima de 10%.")
                return
        self.desconto_pct = pct
        self._atualizar_totais()
        self.busca.focus_set()

    # -- cancelar / finalizar -------------------------------------------------------
    def tecla_f8(self):
        """Cancela a venda em curso (limpa os itens, com confirmação)."""
        if not self.itens and not self.pagamentos:
            return
        if confirmar(self, "Cancelar a venda em curso? Os itens e pagamentos "
                           "serão descartados.", "Cancelar venda"):
            self._limpar_venda()

    def tecla_f9(self):
        """Finaliza a venda."""
        if not self.itens:
            aviso(self, "A venda não tem itens.")
            return
        if services.get_open_cash_register(self.conn) is None:
            erro(self, "Nenhum caixa aberto.")
            if self.app is not None:
                self.app.show("caixa")
            return
        total = self._total()
        pago = round(sum(p["amount"] for p in self.pagamentos), 2)
        if pago + 0.01 < total:
            erro(self, f"Pagamentos insuficientes: total {brl(total)}, "
                       f"pago {brl(pago)}.")
            return
        # TEF para débito/crédito (exceto modo manual).
        provedor_tef = str((self.settings.get("tef") or {}).get(
            "provider", "mock")).lower()
        if provedor_tef != "manual":
            for pag in self.pagamentos:
                if pag["method"] in ("debito", "credito"):
                    try:
                        resultado = get_tef_provider(self.settings).pay(
                            pag["amount"], pag["method"])
                    except NotImplementedError as exc:
                        erro(self, f"TEF não disponível: {exc}")
                        return
                    except Exception as exc:
                        erro(self, f"Falha no TEF: {exc}")
                        return
                    if not resultado.get("approved"):
                        erro(self, "Pagamento recusado no TEF: "
                                   f"{resultado.get('message', '')}")
                        return
        itens = [{"product_id": i["product_id"], "qty": i["qty"],
                  "unit_price": i["unit_price"]} for i in self.itens]
        try:
            venda = services.create_sale(
                self.conn, self.user, itens, list(self.pagamentos),
                customer_id=self.cliente_id,
                discount=self._desconto_valor(),
                resgatar_pontos=self.resgate_pontos)
        except (ValueError, PermissionError) as exc:
            erro(self, exc)
            return
        self._pos_venda(venda)
        self._limpar_venda()

    def _pos_venda(self, venda):
        """Após a venda: pergunta NFC-e, mostra DANFE e imprime o cupom."""
        venda_completa = dict(venda)
        venda_completa["created_at"] = agora()
        emitir = False
        if services.has_permission(self.user, "nfce.emitir"):
            emitir = messagebox.askyesno(
                "NFC-e", "Emitir NFC-e desta venda?\n\n"
                         "(Demonstração — sem valor fiscal.)", parent=self)
        if emitir:
            self._emitir_nfce(venda_completa)
        else:
            if messagebox.askyesno("Cupom", "Imprimir o cupom da venda?",
                                   parent=self):
                self._imprimir_cupom(venda_completa)

    def _emitir_nfce(self, venda):
        numero = int((self.settings.get("nfce") or {}).get("numero_proximo", 1))
        serie = int((self.settings.get("nfce") or {}).get("serie", 1))
        emitente = (self.settings.get("nfce") or {}).get("emitente", {}) or {}
        ambiente = (self.settings.get("nfce") or {}).get("ambiente",
                                                         "homologacao")
        dados = dict(venda)
        dados["numero"] = numero
        dados["serie"] = serie
        try:
            # Guardrail: valida venda, emitente, ambiente, número e série
            # antes de chamar o provedor (em produção, CNPJ válido é
            # obrigatório; em demonstração, só é validado se informado).
            services.validar_nfce_emissao(dados, emitente, ambiente,
                                          numero=numero, serie=serie)
        except ValueError as exc:
            erro(self, f"Não foi possível emitir a NFC-e: {exc}")
            return
        try:
            provedor = (self.app.nfce_provider if self.app is not None
                        else nfce.get_nfce_provider(self.settings))
            with observability.medir("nfce.emitir", usuario=self.user):
                doc = provedor.emitir(dados, emitente, ambiente)
        except Exception as exc:
            erro(self, f"Falha ao emitir a NFC-e: {exc}")
            return
        cursor = self.conn.execute(
            "INSERT INTO nfce_docs (sale_id, numero, serie, chave, status,"
            " ambiente, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (venda["id"], doc["numero"], doc["serie"], doc["chave"],
             doc["status"], ambiente, agora()))
        self.conn.execute("UPDATE sales SET nfce_id = ? WHERE id = ?",
                          (cursor.lastrowid, venda["id"]))
        self.conn.commit()
        # Avança o próximo número e persiste.
        self.settings.setdefault("nfce", {})["numero_proximo"] = numero + 1
        config.save_settings(self.conn, self.settings)
        self._mostrar_danfe(venda, doc)

    def _mostrar_danfe(self, venda, doc):
        janela = modal(self, f"DANFE — NFC-e nº {doc['numero']}", 520, 560)
        texto = tk.Text(janela, font=("Consolas", 10), bg=T.WHITE, fg=T.TEXT)
        texto.pack(fill="both", expand=True, padx=12, pady=12)
        texto.insert("1.0", doc.get("danfe_text", ""))
        texto.configure(state="disabled")

        def _imprimir():
            self._imprimir_cupom(venda)
            janela.destroy()

        rodape = tk.Frame(janela, bg=T.CREAM)
        rodape.pack(fill="x", padx=12, pady=(0, 12))
        tk.Button(rodape, text="Imprimir cupom", command=_imprimir,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=14, pady=7).pack(side="right", padx=4)
        tk.Button(rodape, text="Fechar", command=janela.destroy,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=14, pady=7).pack(side="right", padx=4)

    def _imprimir_cupom(self, venda):
        empresa = (self.settings.get("company") or {}) or {}
        texto = format_receipt(venda, empresa)
        try:
            ok, msg = get_printer(self.settings).print_text(texto)
        except Exception as exc:
            erro(self, f"Falha ao imprimir: {exc}")
            return
        if ok:
            info(self, f"Cupom impresso/salvo em:\n{msg}")
        else:
            erro(self, f"Falha ao imprimir: {msg}")

    def _limpar_venda(self):
        self.itens = []
        self.pagamentos = []
        self.desconto_pct = 0.0
        self.cliente_id = None
        self.cliente_nome = ""
        self.resgate_pontos = 0
        self.resgate_valor = 0.0
        self.lbl_cliente.config(text="Sem cliente")
        self._atualizar_totais()
        self.busca.focus_set()


def _definir(entrada, valor):
    """Preenche o campo de quantidade com o peso (formato pt-BR)."""
    entrada.delete(0, tk.END)
    entrada.insert(0, f"{float(valor):.3f}".replace(".", ","))
