"""Configurações do Zion System: empresa, balança, impressora, TEF, NFC-e,
backup/restore e Sobre.

Salvar exige ``config.alterar`` e usa ``config.save_settings``. O restore
copia o arquivo .db escolhido por cima do banco atual e avisa que é preciso
reiniciar o sistema (a conexão aberta não é fechada aqui).
"""

import shutil
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from zion import __version__, config, services
from zion import theme as T
from zion.db import default_db_path
from zion.hardware import get_printer, get_scale, get_tef_provider
from zion.ui.widgets import (erro, info, linha_campo, tratar_erro)


class ConfiguracoesFrame(tk.Frame):
    """Tela de configurações."""

    def __init__(self, parent, conn, user, settings, app=None, db_path=None):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self.db_path = Path(db_path) if db_path else default_db_path()
        self._montar()

    # -- construção ------------------------------------------------------
    def _montar(self):
        if not services.has_permission(self.user, "config.alterar"):
            tk.Label(self, text="Sem permissão para alterar as configurações.",
                     bg=T.CREAM, fg=T.RED, font=T.FONT_SUBTITLE).pack(
                         pady=40)
            return
        tk.Label(self, text="Configurações", bg=T.CREAM, fg=T.BROWN,
                 font=T.FONT_TITLE).pack(anchor="w", padx=16, pady=(14, 4))
        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.entradas = {}

        self.aba_empresa = tk.Frame(notebook, bg=T.CREAM)
        notebook.add(self.aba_empresa, text="Empresa")
        empresa = self.settings.get("company", {}) or {}
        self._campo(self.aba_empresa, "company.name", "Nome da empresa",
                    empresa.get("name", ""))
        self._campo(self.aba_empresa, "company.cnpj", "CNPJ",
                    empresa.get("cnpj", ""))
        self._campo(self.aba_empresa, "company.address", "Endereço",
                    empresa.get("address", ""))
        self._campo(self.aba_empresa, "company.phone", "Telefone",
                    empresa.get("phone", ""))

        self.aba_balanca = tk.Frame(notebook, bg=T.CREAM)
        notebook.add(self.aba_balanca, text="Balança")
        balanca = self.settings.get("scale", {}) or {}
        self._campo(self.aba_balanca, "scale.mode",
                    "Modo (simulada/serial)",
                    balanca.get("mode", "simulada"))
        self._campo(self.aba_balanca, "scale.port", "Porta serial",
                    balanca.get("port", "COM3"))
        self._campo(self.aba_balanca, "scale.baud", "Baud",
                    str(balanca.get("baud", 9600)))
        tk.Button(self.aba_balanca, text="Testar leitura",
                  command=self._testar_balanca, font=T.FONT_BUTTON,
                  bg=T.BROWN, fg=T.WHITE, padx=14, pady=6).pack(
                      anchor="w", padx=16, pady=10)

        self.aba_impressora = tk.Frame(notebook, bg=T.CREAM)
        notebook.add(self.aba_impressora, text="Impressora")
        impressora = self.settings.get("printer", {}) or {}
        self._campo(self.aba_impressora, "printer.type",
                    "Tipo (usb/rede/sistema)",
                    impressora.get("type", "sistema"))
        self._campo(self.aba_impressora, "printer.vendor_id", "Vendor ID",
                    str(impressora.get("vendor_id") or ""))
        self._campo(self.aba_impressora, "printer.product_id", "Product ID",
                    str(impressora.get("product_id") or ""))
        self._campo(self.aba_impressora, "printer.host", "Host (rede)",
                    impressora.get("host", ""))
        self._campo(self.aba_impressora, "printer.port", "Porta (rede)",
                    str(impressora.get("port", 9100)))
        tk.Button(self.aba_impressora, text="Imprimir teste",
                  command=self._testar_impressora, font=T.FONT_BUTTON,
                  bg=T.BROWN, fg=T.WHITE, padx=14, pady=6).pack(
                      anchor="w", padx=16, pady=10)

        self.aba_tef = tk.Frame(notebook, bg=T.CREAM)
        notebook.add(self.aba_tef, text="TEF")
        tef = self.settings.get("tef", {}) or {}
        self._campo(self.aba_tef, "tef.provider",
                    "Provedor (mock/clisitef/paygo/manual)",
                    tef.get("provider", "mock"))
        tk.Label(self.aba_tef,
                 text="No modo 'manual' o operador cobra na maquininha fora "
                      "do sistema e só registra o pagamento aqui.",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_SMALL,
                 wraplength=600, justify="left").pack(
                     anchor="w", padx=16, pady=6)
        tk.Button(self.aba_tef, text="Testar TEF (R$ 1,00)",
                  command=self._testar_tef, font=T.FONT_BUTTON,
                  bg=T.BROWN, fg=T.WHITE, padx=14, pady=6).pack(
                      anchor="w", padx=16, pady=10)

        self.aba_sync = tk.Frame(notebook, bg=T.CREAM)
        notebook.add(self.aba_sync, text="Sincronização")
        sync_cfg = self.settings.get("sync", {}) or {}
        self._campo(self.aba_sync, "sync.enabled",
                    "Sincronização ligada (True/False)",
                    str(sync_cfg.get("enabled", False)))
        self._campo(self.aba_sync, "sync.supabase_url",
                    "URL do projeto Supabase",
                    sync_cfg.get("supabase_url", ""))
        self._campo(self.aba_sync, "sync.supabase_key",
                    "Chave anon do Supabase (NUNCA a service_role)",
                    sync_cfg.get("supabase_key", ""))
        self._campo(self.aba_sync, "sync.cloudflare_worker_url",
                    "URL do Worker Cloudflare (opcional)",
                    sync_cfg.get("cloudflare_worker_url", ""))
        self._campo(self.aba_sync, "sync.intervalo_minutos",
                    "Intervalo da sincronização automática (minutos)",
                    str(sync_cfg.get("intervalo_minutos", 15)))
        tk.Label(self.aba_sync,
                 text="Sem configuração, o sistema segue 100% local/offline."
                      " Quando o Worker Cloudflare está preenchido, as"
                      " chamadas vão por ele (ele injeta a chave) em vez de"
                      " irem direto ao Supabase. Passo a passo gratuito em"
                      " SYNC.md. A sincronização em si fica na tela"
                      " Sincronização do menu.",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_SMALL,
                 wraplength=600, justify="left").pack(
                     anchor="w", padx=16, pady=6)

        self.aba_nfce = tk.Frame(notebook, bg=T.CREAM)
        notebook.add(self.aba_nfce, text="NFC-e")
        nfc = self.settings.get("nfce", {}) or {}
        emitente = nfc.get("emitente", {}) or {}
        self._campo(self.aba_nfce, "nfce.ambiente",
                    "Ambiente (homologacao/producao)",
                    nfc.get("ambiente", "homologacao"))
        self._campo(self.aba_nfce, "nfce.serie", "Série",
                    str(nfc.get("serie", 1)))
        self._campo(self.aba_nfce, "nfce.numero_proximo", "Próximo número",
                    str(nfc.get("numero_proximo", 1)))
        self._campo(self.aba_nfce, "nfce.emitente.cnpj", "CNPJ do emitente",
                    emitente.get("cnpj", ""))
        self._campo(self.aba_nfce, "nfce.emitente.nome", "Nome do emitente",
                    emitente.get("nome", "Garcia Rações"))
        self._campo(self.aba_nfce, "nfce.emitente.ie", "Inscrição estadual",
                    emitente.get("ie", ""))
        self._campo(self.aba_nfce, "nfce.emitente.uf", "UF",
                    emitente.get("uf", "RJ"))
        self._campo(self.aba_nfce, "nfce.emitente.endereco", "Endereço",
                    emitente.get("endereco", ""))
        self._campo(self.aba_nfce, "nfce.certificado_path",
                    "Caminho do certificado A1",
                    nfc.get("certificado_path", ""))
        self._campo(self.aba_nfce, "nfce.contingencia",
                    "Contingência (True/False)",
                    str(nfc.get("contingencia", False)))

        self.aba_backup = tk.Frame(notebook, bg=T.CREAM)
        notebook.add(self.aba_backup, text="Backup")
        tk.Label(self.aba_backup,
                 text=f"Banco atual: {self.db_path}",
                 bg=T.CREAM, fg=T.TEXT, font=T.FONT_BODY,
                 wraplength=700, justify="left").pack(
                     anchor="w", padx=16, pady=(12, 6))
        tk.Button(self.aba_backup, text="Fazer backup agora",
                  command=self._backup, font=T.FONT_BUTTON,
                  bg=T.GOLD, fg=T.BROWN_DARK, padx=14, pady=7).pack(
                      anchor="w", padx=16, pady=6)
        tk.Button(self.aba_backup, text="Restaurar backup...",
                  command=self._restaurar, font=T.FONT_BUTTON,
                  bg=T.WHITE, fg=T.BROWN, padx=14, pady=7).pack(
                      anchor="w", padx=16, pady=6)
        tk.Label(self.aba_backup,
                 text="A restauração copia o arquivo .db escolhido por cima "
                      "do banco atual. Depois, reinicie o sistema.",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_SMALL,
                 wraplength=600, justify="left").pack(
                     anchor="w", padx=16, pady=6)

        self.aba_sobre = tk.Frame(notebook, bg=T.CREAM)
        notebook.add(self.aba_sobre, text="Sobre")
        tk.Label(self.aba_sobre, text=f"Zion System {__version__}",
                 bg=T.CREAM, fg=T.BROWN, font=T.FONT_TITLE).pack(
                     anchor="w", padx=16, pady=(14, 4))
        tk.Label(self.aba_sobre, text="Garcia Rações — Gestão inteligente "
                                      "para pet shops",
                 bg=T.CREAM, fg=T.TEXT, font=T.FONT_BODY).pack(
                     anchor="w", padx=16)
        tk.Label(self.aba_sobre,
                 text="Sistema local (SQLite + Tkinter). Funciona mesmo sem "
                      "internet.\nDados de demonstração: usuário admin / "
                      "PIN 1234.",
                 bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_BODY,
                 justify="left").pack(anchor="w", padx=16, pady=10)

        botoes = tk.Frame(self, bg=T.CREAM)
        botoes.pack(fill="x", padx=12, pady=(0, 12))
        tk.Button(botoes, text="Salvar configurações", command=self._salvar,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=18, pady=8).pack(side="right")

    def _campo(self, parent, chave, rotulo, valor):
        entrada = linha_campo(parent, rotulo)
        entrada.insert(0, str(valor))
        self.entradas[chave] = entrada

    def _coletar(self):
        """Lê os campos e devolve um dict aninhado de configurações."""
        import copy
        novas = copy.deepcopy(self.settings)
        planos = {}
        for chave, entrada in self.entradas.items():
            planos[chave] = entrada.get().strip()
        for chave, texto in planos.items():
            partes = chave.split(".")
            alvo = novas
            for parte in partes[:-1]:
                alvo = alvo.setdefault(parte, {})
            ultimo = partes[-1]
            atual = alvo.get(ultimo)
            if isinstance(atual, bool):
                alvo[ultimo] = texto.lower() in ("true", "1", "sim", "yes")
            elif isinstance(atual, int):
                try:
                    alvo[ultimo] = int(texto)
                except ValueError:
                    raise ValueError(f"Campo '{chave}' deve ser um número "
                                     f"inteiro.")
            else:
                alvo[ultimo] = texto
        return novas

    # -- ações ------------------------------------------------------------------
    def _salvar(self):
        try:
            services.require_permission(self.user, "config.alterar")
        except PermissionError as exc:
            erro(self, exc)
            return
        try:
            novas = self._coletar()
        except ValueError as exc:
            erro(self, exc)
            return
        try:
            config.save_settings(self.conn, novas)
        except Exception as exc:
            tratar_erro(self, exc)
            return
        self.settings.clear()
        self.settings.update(novas)
        if self.app is not None:
            self.app.recarregar_settings()
        info(self, "Configurações salvas.")

    def _testar_balanca(self):
        try:
            balanca = get_scale(self.settings)
            peso = balanca.read_weight()
        except Exception as exc:
            erro(self, f"Falha ao ler a balança: {exc}")
            return
        if peso is None:
            erro(self, "A balança não devolveu um peso. Verifique a porta "
                       "e o modo configurado.")
        else:
            info(self, f"Peso lido: {peso:.3f} kg")

    def _testar_impressora(self):
        try:
            ok, msg = get_printer(self.settings).print_text(
                "Zion System — teste de impressão\n"
                "Garcia Rações\nObrigado pela preferência!\n")
        except Exception as exc:
            erro(self, f"Falha ao imprimir: {exc}")
            return
        if ok:
            info(self, f"Teste enviado: {msg}")
        else:
            erro(self, f"Falha ao imprimir: {msg}")

    def _testar_tef(self):
        try:
            resultado = get_tef_provider(self.settings).pay(1.00, "debito")
        except NotImplementedError as exc:
            erro(self, f"TEF não disponível: {exc}")
            return
        except Exception as exc:
            erro(self, f"Falha no TEF: {exc}")
            return
        if resultado.get("approved"):
            info(self, f"TEF aprovado (teste): NSU {resultado.get('nsu')}\n"
                       f"{resultado.get('message', '')}")
        else:
            erro(self, f"TEF recusado: {resultado.get('message', '')}")

    def _backup(self):
        if str(self.db_path) == ":memory:":
            erro(self, "Não é possível fazer backup de um banco em memória.")
            return
        if not self.db_path.exists():
            erro(self, f"Banco não encontrado em {self.db_path}.")
            return
        pasta = Path(__file__).resolve().parent.parent / "backups"
        pasta.mkdir(parents=True, exist_ok=True)
        destino = pasta / datetime.now().strftime("zion_%Y%m%d_%H%M%S.db")
        try:
            shutil.copy2(self.db_path, destino)
        except OSError as exc:
            erro(self, f"Falha no backup: {exc}")
            return
        info(self, f"Backup salvo em:\n{destino}")

    def _restaurar(self):
        if str(self.db_path) == ":memory:":
            erro(self, "Não é possível restaurar sobre um banco em memória.")
            return
        caminho = filedialog.askopenfilename(
            parent=self, title="Escolher backup (.db)",
            filetypes=[("Banco SQLite", "*.db"), ("Todos os arquivos", "*.*")])
        if not caminho:
            return
        if not messagebox.askyesno(
                "Restaurar backup",
                "O arquivo escolhido vai substituir o banco atual.\n\n"
                "Depois da restauração, REINICIE o sistema.\n\nContinuar?",
                parent=self):
            return
        try:
            shutil.copy2(caminho, self.db_path)
        except OSError as exc:
            erro(self, f"Falha ao restaurar: {exc}")
            return
        info(self, "Backup restaurado.\n\nReinicie o sistema para usar o "
                   "banco restaurado.")
