"""Tela "Logs e métricas" do Zion System.

Mostra as métricas locais de ``zion.observability`` (vendas de hoje e do
período, tempo médio do PDV, erros por operação) e os últimos eventos
registrados (operação, usuário, duração, status e erro). Tudo local, sem
rede: os eventos ficam em memória e, quando o app roda normalmente, também
em ``logs/zion.log`` ao lado do banco.
"""

import tkinter as tk

from zion import observability, services
from zion import theme as T
from zion.db import hoje
from zion.ui.widgets import Tabela, brl, info


class ObservabilidadeFrame(tk.Frame):
    """Logs e métricas do sistema."""

    def __init__(self, parent, conn, user, settings, app=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self.somente_erros = tk.BooleanVar(value=False)
        self._montar()
        self.atualizar()

    # -- construção ------------------------------------------------------
    def _montar(self):
        tk.Label(self, text="Logs e métricas", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_TITLE).pack(anchor="w", padx=20, pady=(16, 2))
        tk.Label(self, text="Operações registradas nesta sessão e vendas "
                            "da loja — tudo local, sem envio para a internet.",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_BODY).pack(
                     anchor="w", padx=20, pady=(0, 12))

        self.cartoes = tk.Frame(self, bg=T.CREAM)
        self.cartoes.pack(fill="x", padx=20)
        self._cartao("Vendas de hoje", "")
        self._cartao("Ticket médio hoje", "")
        self._cartao("Tempo médio do PDV", "")
        self._cartao("Erros (7 dias)", "")

        caminho = observability.get_log_path()
        texto_log = (f"Arquivo de log: {caminho}" if caminho is not None
                     else "Arquivo de log: só memória nesta sessão"
                            " (banco em memória ou pasta indisponível).")
        tk.Label(self, text=texto_log, bg=T.CREAM, fg=T.TEXT_MUTED,
                 font=T.FONT_SMALL).pack(anchor="w", padx=20, pady=(12, 4))

        botoes = tk.Frame(self, bg=T.CREAM)
        botoes.pack(fill="x", padx=20, pady=(0, 6))
        tk.Checkbutton(botoes, text="Somente erros", variable=self.somente_erros,
                       bg=T.CREAM, fg=T.TEXT, font=T.FONT_BODY,
                       command=self.atualizar).pack(side="left")
        tk.Button(botoes, text="Atualizar", command=self.atualizar,
                  font=T.FONT_BUTTON, bg=T.BROWN, fg=T.WHITE,
                  padx=14, pady=6).pack(side="right")
        tk.Button(botoes, text="Onde fica o log?", command=self._onde_log,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=14, pady=6).pack(side="right", padx=(0, 6))

        tk.Label(self, text="Últimos eventos", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_SUBTITLE).pack(anchor="w", padx=20, pady=(6, 4))
        self.tabela = Tabela(self, [
            ("data", "Data/hora", 150, "w"), ("operacao", "Operação", 150, "w"),
            ("usuario", "Usuário", 130, "w"), ("duracao", "Duração", 90, "e"),
            ("status", "Status", 70, "w"), ("erro", "Erro / detalhe", 420, "w")],
            altura=14)
        self.tabela.pack(fill="both", expand=True, padx=20)

        tk.Label(self, text="Vendas por dia (últimos 7 dias)",
                 bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_SUBTITLE).pack(anchor="w", padx=20, pady=(10, 4))
        self.lbl_vendas_dia = tk.Label(self, text="", bg=T.CREAM, fg=T.TEXT,
                                       font=T.FONT_BODY, anchor="w",
                                       justify="left")
        self.lbl_vendas_dia.pack(anchor="w", padx=20, pady=(0, 16))

    def _cartao(self, titulo, valor):
        cartao = tk.Frame(self.cartoes, bg=T.WHITE,
                          highlightbackground=T.GREY_BORDER,
                          highlightthickness=1, padx=14, pady=10)
        cartao.pack(side="left", fill="both", expand=True, padx=4)
        tk.Label(cartao, text=titulo, bg=T.WHITE, fg=T.TEXT_MUTED,
                 font=T.FONT_SMALL_BOLD, anchor="w").pack(fill="x")
        rotulo = tk.Label(cartao, text=valor, bg=T.WHITE, fg=T.BROWN,
                          font=("Segoe UI", 16, "bold"), anchor="w")
        rotulo.pack(fill="x", pady=(2, 0))
        cartao._rotulo_valor = rotulo
        # Guarda o rótulo na lista de cartões, na ordem de criação.
        if not hasattr(self, "_rotulos"):
            self._rotulos = []
        self._rotulos.append(rotulo)

    # -- dados -------------------------------------------------------------
    def atualizar(self):
        resumo = observability.resumo_metricas(self.conn, dias=7)
        vendas_hoje = resumo["vendas_hoje"]
        tempo_pdv = resumo["tempo_medio_pdv_ms"]
        valores = [
            f"{brl(vendas_hoje['total'])} · {vendas_hoje['qtd']} venda(s)",
            brl(resumo["ticket_medio_hoje"]),
            (f"{tempo_pdv:.0f} ms" if tempo_pdv is not None
             else "sem medições ainda"),
            (f"{resumo['total_erros']} erro(s) em "
             f"{resumo['total_operacoes']} operação(ões)"),
        ]
        for rotulo, valor in zip(getattr(self, "_rotulos", []), valores):
            rotulo.config(text=valor)

        eventos = observability.ler_eventos(
            limite=100, somente_erros=self.somente_erros.get())
        self.tabela.limpar()
        for evento in eventos:
            duracao = (f"{evento.get('duracao_ms'):.0f} ms"
                       if evento.get("duracao_ms") is not None else "—")
            detalhe = evento.get("erro") or evento.get("detalhe") or ""
            self.tabela.adicionar((
                evento.get("ts", ""), evento.get("operacao", ""),
                evento.get("usuario", ""), duracao,
                evento.get("status", ""), detalhe))

        linhas = []
        for dia in resumo["vendas_por_dia"]:
            linhas.append(f"{dia['data']}: {dia['qtd']} venda(s) · "
                         f"{brl(dia['total'])}")
        self.lbl_vendas_dia.config(text="\n".join(linhas))

    def _onde_log(self):
        caminho = observability.get_log_path()
        if caminho is not None:
            info(self, f"O log fica em:\n{caminho}\n\n"
                       "É um arquivo de texto (uma linha JSON por operação),"
                       " com rotação automática. Guarde uma cópia junto com"
                       " o backup do banco quando pedir suporte.",
                 "Arquivo de log")
        else:
            info(self, "Nesta sessão o log está só em memória (banco em"
                       " memória). No PC da loja, rode o Zion System"
                       " normalmente: o log fica em logs/zion.log ao lado"
                       " do zion.db.", "Arquivo de log")
