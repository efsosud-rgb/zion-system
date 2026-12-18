"""Helpers de UI do Zion System (Tkinter puro).

Reúne formatação de moeda, janelas modais, perguntas simples, escolha em
lista e a tabela padrão (ttk.Treeview com barra de rolagem) usada por todas
as telas. Nenhum helper importa hardware diretamente.
"""

import csv
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from zion import theme as T


# ---------------------------------------------------------------------------
# Dinheiro / números
# ---------------------------------------------------------------------------

def brl(valor) -> str:
    """Formata um valor em reais no padrão pt-BR: ``R$ 1.234,56``."""
    try:
        v = float(valor or 0)
    except (TypeError, ValueError):
        v = 0.0
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def parse_brl(texto) -> float:
    """Converte texto digitado ("1.234,56", "1234,56" ou "1234.56") em float.

    Levanta ValueError com mensagem em pt-BR se o texto não for um valor.
    """
    if texto is None:
        raise ValueError("Informe um valor.")
    s = str(texto).strip().replace("R$", "").replace(" ", "")
    if not s:
        raise ValueError("Informe um valor.")
    if "," in s:
        # Formato pt-BR: ponto é milhar, vírgula é decimal.
        s = s.replace(".", "").replace(",", ".")
    try:
        return round(float(s), 2)
    except ValueError:
        raise ValueError(f"Valor inválido: {texto!r}. Use o formato 1234,56.")


def parse_numero(texto, nome="Quantidade") -> float:
    """Converte texto em número (aceita vírgula decimal)."""
    if texto is None:
        raise ValueError(f"Informe {nome.lower()}.")
    s = str(texto).strip().replace(" ", "")
    if not s:
        raise ValueError(f"Informe {nome.lower()}.")
    try:
        return float(s.replace(",", "."))
    except ValueError:
        raise ValueError(f"{nome} inválida: {texto!r}.")


# ---------------------------------------------------------------------------
# Mensagens
# ---------------------------------------------------------------------------

def erro(parent, mensagem, titulo="Erro"):
    """Mostra um erro (messagebox) com a mensagem da regra violada."""
    messagebox.showerror(titulo, str(mensagem), parent=parent)


def aviso(parent, mensagem, titulo="Atenção"):
    messagebox.showwarning(titulo, str(mensagem), parent=parent)


def info(parent, mensagem, titulo="Zion System"):
    messagebox.showinfo(titulo, str(mensagem), parent=parent)


def confirmar(parent, mensagem, titulo="Confirmar") -> bool:
    """Pergunta sim/não. True se o usuário confirmar."""
    return messagebox.askyesno(titulo, str(mensagem), parent=parent)


def tratar_erro(parent, exc):
    """Mostra PermissionError como 'Sem permissão' e o resto como erro comum."""
    if isinstance(exc, PermissionError):
        messagebox.showerror("Sem permissão", str(exc), parent=parent)
    else:
        messagebox.showerror("Erro", str(exc), parent=parent)


# ---------------------------------------------------------------------------
# Janela modal
# ---------------------------------------------------------------------------

def modal(parent, titulo, largura=460, altura=320):
    """Cria uma janela modal centralizada sobre ``parent`` e a devolve."""
    janela = tk.Toplevel(parent)
    janela.title(titulo)
    janela.transient(parent)
    janela.grab_set()
    janela.configure(bg=T.CREAM)
    janela.resizable(False, False)
    try:
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - largura) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - altura) // 2)
        janela.geometry(f"{largura}x{altura}+{x}+{y}")
    except tk.TclError:
        janela.geometry(f"{largura}x{altura}")
    return janela


def linha_campo(parent, rotulo, largura=40):
    """Uma linha de formulário: rótulo à esquerda + Entry. Devolve o Entry."""
    frame = tk.Frame(parent, bg=T.CREAM)
    frame.pack(fill="x", pady=3)
    tk.Label(frame, text=rotulo, bg=T.CREAM, fg=T.TEXT, font=T.FONT_BODY,
             width=20, anchor="w").pack(side="left")
    entrada = tk.Entry(frame, font=T.FONT_BODY, width=largura)
    entrada.pack(side="left", fill="x", expand=True)
    return entrada


def botoes_rodape(parent, botoes):
    """Linha de botões no rodapé de um modal. ``botoes``: [(texto, comando)]."""
    frame = tk.Frame(parent, bg=T.CREAM)
    frame.pack(fill="x", pady=(12, 0))
    for texto, comando in botoes:
        tk.Button(frame, text=texto, command=comando, font=T.FONT_BUTTON,
                  bg=T.GOLD, fg=T.BROWN_DARK, activebackground=T.GOLD_DARK,
                  padx=14, pady=6).pack(side="right", padx=4)


# ---------------------------------------------------------------------------
# Perguntas simples (modais que devolvem um valor ou None)
# ---------------------------------------------------------------------------

def perguntar_numero(parent, titulo, rotulo, padrao="", permitir_negativo=False):
    """Pergunta um número em modal. Devolve float ou None (cancelado)."""
    janela = modal(parent, titulo, 380, 170)
    resultado = {"valor": None}

    tk.Label(janela, text=rotulo, bg=T.CREAM, fg=T.TEXT,
             font=T.FONT_BODY).pack(pady=(16, 4), padx=16, anchor="w")
    entrada = tk.Entry(janela, font=("Segoe UI", 14))
    entrada.pack(fill="x", padx=16)
    if padrao != "":
        entrada.insert(0, str(padrao))
    entrada.focus_set()
    entrada.select_range(0, tk.END)

    def _ok(_event=None):
        try:
            valor = parse_numero(entrada.get())
        except ValueError as exc:
            erro(janela, exc)
            return
        if not permitir_negativo and valor <= 0:
            erro(janela, "O valor deve ser maior que zero.")
            return
        resultado["valor"] = valor
        janela.destroy()

    entrada.bind("<Return>", _ok)
    botoes_rodape(janela, [("Cancelar", janela.destroy), ("Confirmar", _ok)])
    janela.wait_window()
    return resultado["valor"]


def perguntar_texto(parent, titulo, rotulo, padrao=""):
    """Pergunta um texto em modal. Devolve str ou None (cancelado)."""
    janela = modal(parent, titulo, 420, 180)
    resultado = {"valor": None}

    tk.Label(janela, text=rotulo, bg=T.CREAM, fg=T.TEXT,
             font=T.FONT_BODY).pack(pady=(16, 4), padx=16, anchor="w")
    entrada = tk.Entry(janela, font=T.FONT_BODY)
    entrada.pack(fill="x", padx=16)
    if padrao:
        entrada.insert(0, padrao)
    entrada.focus_set()

    def _ok(_event=None):
        resultado["valor"] = entrada.get().strip()
        janela.destroy()

    entrada.bind("<Return>", _ok)
    botoes_rodape(janela, [("Cancelar", janela.destroy), ("Confirmar", _ok)])
    janela.wait_window()
    return resultado["valor"]


def escolher_lista(parent, titulo, opcoes, texto_vazio="Nenhum item encontrado."):
    """Escolha em lista modal.

    ``opcoes``: lista de (rótulo, valor). Devolve o valor escolhido ou None.
    Enter / duplo clique confirma; Esc cancela.
    """
    janela = modal(parent, titulo, 520, 340)
    resultado = {"valor": None}

    lista = tk.Listbox(janela, font=T.FONT_BODY, bg=T.WHITE, fg=T.TEXT,
                       selectmode=tk.SINGLE)
    lista.pack(fill="both", expand=True, padx=12, pady=12)
    for rotulo, _valor in opcoes:
        lista.insert(tk.END, rotulo)
    if opcoes:
        lista.selection_set(0)
        lista.focus_set()
    else:
        tk.Label(janela, text=texto_vazio, bg=T.CREAM, fg=T.TEXT_MUTED,
                 font=T.FONT_BODY).pack(pady=4)

    def _ok(_event=None):
        sel = lista.curselection()
        if sel:
            resultado["valor"] = opcoes[sel[0]][1]
        janela.destroy()

    lista.bind("<Return>", _ok)
    lista.bind("<Double-Button-1>", _ok)
    janela.bind("<Escape>", lambda _e: janela.destroy())
    botoes_rodape(janela, [("Cancelar", janela.destroy), ("Escolher", _ok)])
    janela.wait_window()
    return resultado["valor"]


# ---------------------------------------------------------------------------
# Tabela padrão
# ---------------------------------------------------------------------------

class Tabela(tk.Frame):
    """ttk.Treeview com barra de rolagem vertical, pronta para as telas.

    ``colunas``: lista de (chave, título, largura, âncora).
    """

    def __init__(self, parent, colunas, altura=12, **kwargs):
        super().__init__(parent, bg=T.CREAM, **kwargs)
        chaves = [c[0] for c in colunas]
        self.tree = ttk.Treeview(self, columns=chaves, show="headings",
                                 height=altura, selectmode="browse")
        for chave, titulo, largura, *resto in colunas:
            ancora = resto[0] if resto else "w"
            self.tree.heading(chave, text=titulo)
            self.tree.column(chave, width=largura, anchor=ancora)
        rolagem = ttk.Scrollbar(self, orient="vertical",
                                command=self.tree.yview)
        self.tree.configure(yscrollcommand=rolagem.set)
        self.tree.pack(side="left", fill="both", expand=True)
        rolagem.pack(side="right", fill="y")

    def limpar(self):
        for item in self.tree.get_children():
            self.tree.delete(item)

    def adicionar(self, valores, iid=None, tags=()):
        return self.tree.insert("", "end", iid=iid, values=valores, tags=tags)

    def selecionado(self):
        """Devolve os valores da linha selecionada, ou None."""
        sel = self.tree.selection()
        if not sel:
            return None
        return self.tree.item(sel[0], "values")

    def selecionar_primeiro(self):
        filhos = self.tree.get_children()
        if filhos:
            self.tree.selection_set(filhos[0])
            self.tree.focus(filhos[0])


# ---------------------------------------------------------------------------
# Exportação CSV
# ---------------------------------------------------------------------------

def exportar_csv(parent, titulo, colunas, linhas):
    """Salva ``linhas`` (lista de tuplas) em CSV escolhido pelo usuário."""
    caminho = filedialog.asksaveasfilename(
        parent=parent, title=titulo, defaultextension=".csv",
        filetypes=[("CSV", "*.csv"), ("Todos os arquivos", "*.*")])
    if not caminho:
        return False
    try:
        with open(caminho, "w", newline="", encoding="utf-8-sig") as arquivo:
            escritor = csv.writer(arquivo, delimiter=";")
            escritor.writerow(colunas)
            escritor.writerows(linhas)
    except OSError as exc:
        erro(parent, f"Não foi possível salvar o arquivo: {exc}")
        return False
    info(parent, f"Arquivo salvo em:\n{caminho}", "Exportar CSV")
    return True
