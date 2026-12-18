"""Tela de NFC-e do Zion System.

Lista os documentos de ``nfce_docs`` e permite consultar, cancelar e
inutilizar usando o provedor de demonstração (compartilhado com o App, para
que os documentos emitidos nesta sessão possam ser consultados).

AVISO: as NFC-e aqui são de DEMONSTRAÇÃO — não têm valor fiscal. Para emitir
de verdade é preciso certificado digital A1 e homologação na SEFAZ.
"""

import tkinter as tk

from zion import nfce, services
from zion import theme as T
from zion.db import agora
from zion.ui.widgets import (Tabela, aviso, erro, info, perguntar_numero,
                             perguntar_texto, tratar_erro)

AVISO = ("MODO DEMONSTRAÇÃO — as NFC-e emitidas aqui NÃO têm valor fiscal. "
         "Para emitir de verdade é preciso certificado digital A1 e "
         "homologação na SEFAZ (ver README).")


class NfceFrame(tk.Frame):
    """Tela de NFC-e."""

    def __init__(self, parent, conn, user, settings, app=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self._montar()

    def _provedor(self):
        if self.app is not None and getattr(self.app, "nfce_provider", None):
            return self.app.nfce_provider
        return nfce.get_nfce_provider(self.settings)

    def _montar(self):
        tk.Label(self, text="NFC-e", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_TITLE).pack(anchor="w", padx=16, pady=(14, 4))
        faixa = tk.Frame(self, bg="#FFF3CD",
                         highlightbackground=T.GOLD, highlightthickness=1)
        faixa.pack(fill="x", padx=16, pady=(0, 10))
        tk.Label(faixa, text=AVISO, bg="#FFF3CD", fg=T.BROWN,
                 font=T.FONT_BODY_BOLD, wraplength=1000,
                 justify="left").pack(anchor="w", padx=12, pady=8)

        self.tabela = Tabela(self, [
            ("id", "ID", 50, "e"), ("numero", "Número", 90, "e"),
            ("serie", "Série", 70, "e"), ("chave", "Chave de acesso", 460, "w"),
            ("status", "Status", 120, "w"), ("data", "Data", 170, "w")],
            altura=18)
        self.tabela.pack(fill="both", expand=True, padx=16)

        botoes = tk.Frame(self, bg=T.CREAM)
        botoes.pack(fill="x", padx=16, pady=10)
        tk.Button(botoes, text="Consultar", command=self._consultar,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=16, pady=7).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Cancelar", command=self._cancelar,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=16, pady=7).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Inutilizar número", command=self._inutilizar,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=16, pady=7).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Atualizar", command=self.atualizar,
                  font=T.FONT_BUTTON, bg=T.BROWN, fg=T.WHITE,
                  padx=16, pady=7).pack(side="right")
        self.atualizar()

    def atualizar(self):
        linhas = self.conn.execute(
            "SELECT * FROM nfce_docs ORDER BY id DESC LIMIT 200").fetchall()
        self.tabela.limpar()
        for doc in linhas:
            self.tabela.adicionar((
                doc["id"], doc["numero"], doc["serie"], doc["chave"] or "",
                doc["status"], doc["created_at"]))

    def _doc_selecionado(self):
        sel = self.tabela.selecionado()
        if sel is None:
            aviso(self, "Selecione um documento.")
            return None
        return self.conn.execute("SELECT * FROM nfce_docs WHERE id = ?",
                                 (sel[0],)).fetchone()

    def _consultar(self):
        doc = self._doc_selecionado()
        if doc is None:
            return
        resultado = self._provedor().consultar(doc["chave"] or "")
        info(self, f"Chave: {resultado.get('chave')}\n"
                   f"Status: {resultado.get('status')}\n"
                   f"{resultado.get('message', '')}", "Consultar NFC-e")

    def _cancelar(self):
        doc = self._doc_selecionado()
        if doc is None:
            return
        try:
            services.require_permission(self.user, "nfce.cancelar")
        except PermissionError as exc:
            erro(self, exc)
            return
        justificativa = perguntar_texto(self, "Cancelar NFC-e",
                                        "Justificativa do cancelamento:")
        if justificativa is None or not justificativa:
            return
        resultado = self._provedor().cancelar(doc["chave"] or "", justificativa)
        if resultado.get("status") == "cancelada":
            self.conn.execute(
                "UPDATE nfce_docs SET status = 'cancelada' WHERE id = ?",
                (doc["id"],))
            self.conn.commit()
        info(self, resultado.get("message", ""), "Cancelar NFC-e")
        self.atualizar()

    def _inutilizar(self):
        try:
            services.require_permission(self.user, "nfce.cancelar")
        except PermissionError as exc:
            erro(self, exc)
            return
        numero = perguntar_numero(self, "Inutilizar número",
                                  "Número da NFC-e a inutilizar:")
        if numero is None:
            return
        justificativa = perguntar_texto(self, "Inutilizar número",
                                        "Justificativa:")
        if justificativa is None or not justificativa:
            return
        resultado = self._provedor().inutilizar(int(numero), justificativa)
        if resultado.get("status") == "inutilizada":
            serie = int((self.settings.get("nfce") or {}).get("serie", 1))
            self.conn.execute(
                "INSERT INTO nfce_docs (numero, serie, chave, status,"
                " ambiente, created_at) VALUES (?, ?, '', 'inutilizada', ?, ?)",
                (int(numero), serie,
                 (self.settings.get("nfce") or {}).get("ambiente",
                                                       "homologacao"),
                 agora()))
            self.conn.commit()
        info(self, resultado.get("message", ""), "Inutilizar número")
        self.atualizar()
