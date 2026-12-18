"""Importação de produtos por planilha — janela Tkinter.

Fluxo: escolher o arquivo (.xlsx/.csv) -> corrigir o mapeamento de colunas
-> ver a prévia (primeiras linhas + contagem de novos/atualizados/
ignorados/erros) -> confirmar -> gravar via ``services.import_products``.
Também gera o arquivo modelo (.xlsx/.csv) com os cabeçalhos esperados.
"""

import tkinter as tk
from tkinter import filedialog, ttk

from zion import import_products, services
from zion import theme as T
from zion.ui.widgets import (Tabela, aviso, confirmar, erro, info, modal,
                             tratar_erro)

_NAO_IMPORTAR = "(não importar)"


def baixar_modelo(parent):
    """Pergunta onde salvar e gera o arquivo modelo de importação."""
    caminho = filedialog.asksaveasfilename(
        parent=parent, title="Baixar modelo de importação",
        defaultextension=".xlsx", initialfile="modelo_produtos.xlsx",
        filetypes=[("Excel", "*.xlsx"), ("CSV", "*.csv"),
                   ("Todos os arquivos", "*.*")])
    if not caminho:
        return False
    try:
        import_products.build_template(caminho)
    except (ValueError, OSError) as exc:
        erro(parent, exc)
        return False
    info(parent, f"Modelo salvo em:\n{caminho}", "Baixar modelo")
    return True


def abrir_importacao(parent, conn, user, on_done=None):
    """Abre a janela de importação. ``on_done`` é chamado após gravar,
    para a tela de origem atualizar sua lista."""
    try:
        services.require_permission(user, "produto.cadastrar")
    except PermissionError as exc:
        erro(parent, exc)
        return
    caminho = filedialog.askopenfilename(
        parent=parent, title="Importar produtos — escolher planilha",
        filetypes=[("Excel", "*.xlsx"), ("CSV", "*.csv"),
                   ("Todos os arquivos", "*.*")])
    if not caminho:
        return
    try:
        cabecalhos, linhas_brutas = import_products.read_spreadsheet(caminho)
    except ValueError as exc:
        erro(parent, exc)
        return
    mapeamento = import_products.detect_mapping(cabecalhos)
    if not mapeamento.get("name"):
        erro(parent,
             "Não foi possível identificar a coluna de nome do produto"
             " (ex.: 'Produto' ou 'Nome'). Verifique o cabeçalho da planilha.")
        return

    janela = modal(parent, "Importar produtos — Excel/CSV", 820, 640)
    estado = {"produtos": [], "erros": [], "resumo": None,
              "classificados": []}

    tk.Label(janela, text=f"Arquivo: {caminho}", bg=T.CREAM, fg=T.TEXT,
             font=T.FONT_BODY, wraplength=780, justify="left").pack(
                 anchor="w", padx=16, pady=(12, 4))
    tk.Label(janela, text="Confira o mapeamento das colunas antes de importar.",
             bg=T.CREAM, fg=T.TEXT_MUTED, font=T.FONT_BODY).pack(
                 anchor="w", padx=16)

    # --- Mapeamento de colunas (correção manual) ---
    quadro_mapa = tk.Frame(janela, bg=T.CREAM)
    quadro_mapa.pack(fill="x", padx=16, pady=6)
    combos = {}
    opcoes = [_NAO_IMPORTAR] + [c for c in cabecalhos if c]
    for i, campo in enumerate(import_products.FIELDS):
        linha = i // 3
        coluna = i % 3
        celula = tk.Frame(quadro_mapa, bg=T.CREAM)
        celula.grid(row=linha, column=coluna, sticky="w", padx=(0, 18),
                    pady=2)
        tk.Label(celula, text=import_products.FIELD_LABELS[campo] + ":",
                 bg=T.CREAM, fg=T.TEXT, font=T.FONT_BODY, width=16,
                 anchor="w").pack(side="left")
        combo = ttk.Combobox(celula, values=opcoes, font=T.FONT_BODY,
                             state="readonly", width=22)
        combo.pack(side="left")
        detectado = mapeamento.get(campo)
        combo.set(detectado if detectado else _NAO_IMPORTAR)
        combos[campo] = combo

    # --- Opções ---
    quadro_opcoes = tk.Frame(janela, bg=T.CREAM)
    quadro_opcoes.pack(fill="x", padx=16, pady=(2, 4))
    var_somente_novos = tk.BooleanVar(value=False)
    var_desativar = tk.BooleanVar(value=False)
    tk.Checkbutton(quadro_opcoes, text="Somente novos (não atualizar os"
                   " produtos já cadastrados)", variable=var_somente_novos,
                   bg=T.CREAM, fg=T.TEXT, font=T.FONT_BODY).pack(anchor="w")
    tk.Checkbutton(quadro_opcoes, text="Desativar produtos fora da planilha"
                   " (útil na migração inicial)", variable=var_desativar,
                   bg=T.CREAM, fg=T.TEXT, font=T.FONT_BODY).pack(anchor="w")

    # --- Prévia ---
    rotulo_resumo = tk.Label(janela, text="", bg=T.CREAM, fg=T.BROWN,
                             font=T.FONT_BODY_BOLD, wraplength=780,
                             justify="left")
    rotulo_resumo.pack(anchor="w", padx=16, pady=(6, 2))
    tabela = Tabela(janela, [
        ("linha", "Linha", 60, "e"), ("produto", "Produto", 300, "w"),
        ("acao", "Ação", 110, "w"), ("preco", "Preço venda", 110, "e"),
        ("estoque", "Estoque", 90, "e")], altura=8)
    tabela.pack(fill="both", expand=True, padx=16)
    rotulo_erros = tk.Label(janela, text="", bg=T.CREAM, fg=T.RED,
                            font=T.FONT_BODY, wraplength=780, justify="left")
    rotulo_erros.pack(anchor="w", padx=16, pady=(2, 4))

    def _mapeamento_atual():
        mapa = {}
        for campo, combo in combos.items():
            valor = combo.get()
            mapa[campo] = None if valor == _NAO_IMPORTAR else valor
        return mapa

    def _atualizar_previa():
        mapa = _mapeamento_atual()
        if not mapa.get("name"):
            erro(janela, "Selecione a coluna de nome do produto"
                         " (campo 'Produto').")
            return False
        try:
            produtos, erros = import_products.normalize_rows(
                cabecalhos, linhas_brutas, mapa)
        except ValueError as exc:
            erro(janela, exc)
            return False
        classificados, resumo = import_products.classify_products(
            conn, produtos, only_new=var_somente_novos.get())
        estado.update({"produtos": produtos, "erros": erros,
                       "resumo": resumo, "classificados": classificados})
        tabela.limpar()
        for item in classificados[:8]:
            if item["duplicado"]:
                continue
            p = item["produto"]
            preco = (f"R$ {p['sale_price']:.2f}".replace(".", ",")
                     if p.get("sale_price") is not None else "—")
            estoque = (f"{p['stock']:g}".replace(".", ",")
                       if p.get("stock") is not None else "—")
            tabela.adicionar((p["_linha"], p["name"],
                              {"criar": "Novo", "atualizar": "Atualizar",
                               "ignorar": "Ignorar"}[item["acao"]],
                              preco, estoque))
        total = len(produtos)
        rotulo_resumo.config(
            text=f"Prévia: {total} linha(s) válida(s) — {resumo['novos']} novo(s),"
                 f" {resumo['atualizados']} atualizado(s),"
                 f" {resumo['ignorados']} ignorado(s),"
                 f" {resumo['duplicados']} duplicado(s),"
                 f" {len(erros)} erro(s).")
        if erros:
            detalhes = "; ".join(
                f"linha {e['linha']}: {e['erro']}" for e in erros[:3])
            resto = f" (+{len(erros) - 3} erro(s))" if len(erros) > 3 else ""
            rotulo_erros.config(
                text=f"Linhas com erro (não serão importadas): {detalhes}{resto}")
        else:
            rotulo_erros.config(text="")
        return True

    def _importar():
        if not _atualizar_previa():
            return
        resumo = estado["resumo"]
        mensagem = (
            f"Importar {len(estado['produtos'])} produto(s)?\n"
            f"• {resumo['novos']} novo(s)\n"
            f"• {resumo['atualizados']} atualizado(s)\n"
            f"• {resumo['ignorados']} ignorado(s)\n"
            f"• {resumo['duplicados']} duplicado(s) (não importados)\n"
            f"• {len(estado['erros'])} linha(s) com erro (não importadas)")
        if var_desativar.get():
            mensagem += ("\n\nAtenção: produtos ativos fora da planilha"
                         " serão DESATIVADOS.")
        if not confirmar(janela, mensagem, "Confirmar importação"):
            return
        try:
            relatorio = services.import_products(
                conn, user, estado["produtos"],
                only_new=var_somente_novos.get(),
                deactivate_missing=var_desativar.get())
        except (ValueError, PermissionError) as exc:
            erro(janela, exc)
            return
        texto = (
            "Importação concluída:\n"
            f"• {relatorio['criados']} criado(s)\n"
            f"• {relatorio['atualizados']} atualizado(s)\n"
            f"• {relatorio['ignorados']} ignorado(s)\n"
            f"• {relatorio['duplicados']} duplicado(s)\n"
            f"• {relatorio['desativados']} desativado(s)")
        if relatorio["erros"]:
            detalhes = "\n".join(
                f"linha {e['linha']}: {e['produto']} — {e['erro']}"
                for e in relatorio["erros"][:10])
            texto += f"\n\nErros na gravação:\n{detalhes}"
        info(janela, texto, "Importação de produtos")
        janela.destroy()
        if on_done is not None:
            on_done()

    rodape = tk.Frame(janela, bg=T.CREAM)
    rodape.pack(fill="x", padx=16, pady=10)
    tk.Button(rodape, text="Baixar modelo", command=lambda: baixar_modelo(janela),
              font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
              padx=14, pady=6).pack(side="left", padx=(0, 6))
    tk.Button(rodape, text="Ver prévia", command=_atualizar_previa,
              font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
              padx=14, pady=6).pack(side="left", padx=(0, 6))
    tk.Button(rodape, text="Fechar", command=janela.destroy,
              font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
              padx=14, pady=6).pack(side="right", padx=(0, 6))
    tk.Button(rodape, text="Importar", command=_importar,
              font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
              padx=16, pady=6).pack(side="right")

    _atualizar_previa()
    janela.wait_window()
