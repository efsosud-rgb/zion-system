"""Tela "Sincronização" do Zion System.

Mostra o status da sincronização com o app mobile (Supabase + Cloudflare
Worker): sincronizado / pendente (N itens) / offline / erro, hora da
última sincronização, provedor em uso e a fila local de mudanças. O botão
"Sincronizar agora" envia a fila e baixa as mudanças da nuvem; "Testar
conexão" verifica URL e chave sem enviar nada. Sem configuração, a tela
mostra "desligado" e orienta a configurar em Configurações > Sincronização
— o PDV continua 100% offline.

Sincronizar exige ``config.alterar``; ver o status exige ``relatorio.ver``
(é a permissão do item de menu).
"""

import tkinter as tk

from zion import config, services, sync
from zion import theme as T
from zion.ui.widgets import Tabela, erro, info, tratar_erro


class SincronizacaoFrame(tk.Frame):
    """Status e fila da sincronização com o mobile."""

    def __init__(self, parent, conn, user, settings, app=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self._montar()
        self.atualizar()

    # -- construção ------------------------------------------------------
    def _montar(self):
        tk.Label(self, text="Sincronização com o app mobile",
                 bg=T.CREAM, fg=T.BROWN, font=T.FONT_TITLE).pack(
                     anchor="w", padx=20, pady=(16, 2))
        tk.Label(self, text="O PDV continua offline: as mudanças entram na"
                            " fila local e são enviadas quando houver"
                            " internet. Vendas nunca são sobrescritas.",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_BODY).pack(
                     anchor="w", padx=20, pady=(0, 12))

        self.cartoes = tk.Frame(self, bg=T.CREAM)
        self.cartoes.pack(fill="x", padx=20)
        self.lbl_status = self._cartao("Status", "")
        self.lbl_pendentes = self._cartao("Pendentes", "")
        self.lbl_ultima = self._cartao("Última sincronização", "")
        self.lbl_provedor = self._cartao("Provedor", "")

        self.lbl_erro = tk.Label(self, text="", bg=T.CREAM, fg=T.RED,
                                 font=T.FONT_BODY, wraplength=900,
                                 justify="left")
        self.lbl_erro.pack(anchor="w", padx=20, pady=(10, 0))

        botoes = tk.Frame(self, bg=T.CREAM)
        botoes.pack(fill="x", padx=20, pady=(10, 6))
        tk.Button(botoes, text="Sincronizar agora",
                  command=self._sincronizar, font=T.FONT_BUTTON,
                  bg=T.GOLD, fg=T.BROWN_DARK, padx=18, pady=8).pack(
                      side="left")
        tk.Button(botoes, text="Testar conexão",
                  command=self._testar, font=T.FONT_BUTTON,
                  bg=T.BROWN, fg=T.WHITE, padx=14, pady=8).pack(
                      side="left", padx=(8, 0))
        tk.Button(botoes, text="Atualizar",
                  command=self.atualizar, font=T.FONT_BUTTON,
                  bg=T.WHITE, fg=T.BROWN, padx=14, pady=8).pack(
                      side="right")

        tk.Label(self, text="Fila de sincronização (mais recentes)",
                 bg=T.CREAM, fg=T.BROWN, font=T.FONT_SUBTITLE).pack(
                     anchor="w", padx=20, pady=(6, 4))
        self.tabela = Tabela(self, [
            ("id", "Nº", 50, "e"), ("entidade", "Entidade", 90, "w"),
            ("local", "ID local", 70, "e"), ("operacao", "Operação", 90, "w"),
            ("status", "Status", 90, "w"), ("tentativas", "Tent.", 60, "e"),
            ("erro", "Último erro", 300, "w"),
            ("criado", "Criado em", 150, "w")],
            altura=14)
        self.tabela.pack(fill="both", expand=True, padx=20, pady=(0, 16))

    def _cartao(self, titulo, valor):
        quadro = tk.Frame(self.cartoes, bg=T.WHITE, relief="solid",
                          borderwidth=1)
        quadro.pack(side="left", fill="x", expand=True, padx=(0, 10))
        tk.Label(quadro, text=titulo, bg=T.WHITE, fg=T.TEXT_MUTED,
                 font=T.FONT_SMALL_BOLD).pack(anchor="w", padx=12, pady=(8, 0))
        rotulo = tk.Label(quadro, text=valor, bg=T.WHITE, fg=T.BROWN,
                          font=T.FONT_SUBTITLE)
        rotulo.pack(anchor="w", padx=12, pady=(0, 8))
        return rotulo

    # -- dados ------------------------------------------------------------
    def atualizar(self):
        try:
            status = sync.get_sync_status(self.conn, self.settings)
        except Exception as exc:
            erro(self, f"Não foi possível ler o status: {exc}")
            return
        rotulos = {
            "desligado": "Desligado",
            "nao_configurado": "Não configurado",
            "sincronizado": "Sincronizado",
            "pendente": f"Pendente ({status['pendentes']} itens)",
            "erro": "Erro na última tentativa",
        }
        self.lbl_status.config(text=rotulos.get(status["status"],
                                                status["status"]))
        self.lbl_pendentes.config(text=str(status["pendentes"]))
        self.lbl_ultima.config(
            text=status["ultima_sincronizacao"] or "nunca")
        self.lbl_provedor.config(text=status["provedor"] or "—")
        self.lbl_erro.config(text=status["ultimo_erro"] or "")
        self.tabela.limpar()
        for item in sync.listar_fila(self.conn, limite=100):
            self.tabela.adicionar((
                item["id"], item["entidade"], item["local_id"],
                item["operacao"], item["status"], item["tentativas"],
                item.get("ultimo_erro") or "", item["created_at"]))

    # -- ações ------------------------------------------------------------
    def _sincronizar(self):
        try:
            services.require_permission(self.user, "config.alterar")
        except PermissionError as exc:
            erro(self, exc)
            return
        try:
            resultado = sync.sincronizar(
                self.conn, settings=self.settings, usuario=self.user)
        except Exception as exc:
            tratar_erro(self, exc)
            return
        self.atualizar()
        if resultado["status"] == "desligado":
            info(self, "Sincronização desligada ou sem configuração.\n\n"
                       "Configure em Configurações > Sincronização"
                       " (ver SYNC.md).")
        elif resultado["erros"]:
            erro(self, "Sincronização com falhas:\n\n"
                       + "\n".join(resultado["erros"][:3]))
        else:
            info(self, f"Sincronização concluída.\n\n"
                       f"{resultado['enviados']} enviados, "
                       f"{resultado['aplicados']} mudanças aplicadas"
                       f" da nuvem, {resultado['ignorados']} ignoradas.")

    def _testar(self):
        provedor = sync.get_sync_provider(self.settings)
        if provedor is None:
            info(self, "Sincronização desligada ou sem configuração.\n\n"
                       "Configure em Configurações > Sincronização"
                       " (ver SYNC.md).")
            return
        try:
            ok, mensagem = provedor.test_connection()
        except Exception as exc:
            tratar_erro(self, exc)
            return
        if ok:
            info(self, mensagem)
        else:
            erro(self, mensagem)
