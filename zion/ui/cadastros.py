"""Cadastros do Zion System: produtos, clientes, fornecedores e usuários.

Abas em ttk.Notebook. Todos os CRUDs passam por ``zion.services``
(create_*/update_*/desativar_*), que validam os dados (preços e estoque
nunca negativos, CPF/CNPJ com dígitos verificadores, e-mail válido, PIN
de 4 a 8 dígitos) e registram auditoria. Salvar produto exige
``produto.cadastrar``/``produto.editar``; a aba de usuários exige
``usuario.gerenciar``. O PIN é salvo com ``db.hash_pin`` e nunca é exibido.
"""

import tkinter as tk
from tkinter import ttk

from zion import services
from zion import theme as T
from zion.ui.importacao import abrir_importacao
from zion.ui.widgets import (Tabela, aviso, brl, confirmar, erro, info,
                             linha_campo, modal, parse_brl, parse_numero,
                             tratar_erro)

UNIDADES = ("kg", "un", "pct", "g")
PAPEIS = ("administrador", "gerente", "caixa", "estoque")


class CadastrosFrame(tk.Frame):
    """CRUDs em abas: Produtos, Clientes, Fornecedores, Usuários."""

    def __init__(self, parent, conn, user, settings, app=None, tab="produtos"):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        self.settings = settings
        self.app = app
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=12)
        self.aba_produtos = ProdutosTab(self.notebook, conn, user)
        self.aba_clientes = ClientesTab(self.notebook, conn, user)
        self.aba_fornecedores = FornecedoresTab(self.notebook, conn, user)
        self.aba_usuarios = UsuariosTab(self.notebook, conn, user)
        self.notebook.add(self.aba_produtos, text="Produtos")
        self.notebook.add(self.aba_clientes, text="Clientes")
        self.notebook.add(self.aba_fornecedores, text="Fornecedores")
        self.notebook.add(self.aba_usuarios, text="Usuários")
        abas = {"produtos": 0, "clientes": 1, "fornecedores": 2, "usuarios": 3}
        self.notebook.select(abas.get(tab, 0))
        if not services.has_permission(user, "usuario.gerenciar"):
            self.notebook.tab(3, state="disabled")


# ---------------------------------------------------------------------------
# Base das abas
# ---------------------------------------------------------------------------

class _AbaBase(tk.Frame):
    """Barra de busca + tabela + botões Novo/Editar/Excluir."""

    def __init__(self, parent, conn, user, colunas, titulo_busca="Buscar:"):
        super().__init__(parent, bg=T.CREAM)
        self.conn = conn
        self.user = user
        topo = tk.Frame(self, bg=T.CREAM)
        topo.pack(fill="x", padx=10, pady=(10, 6))
        tk.Label(topo, text=titulo_busca, bg=T.CREAM, fg=T.TEXT,
                 font=T.FONT_BODY_BOLD).pack(side="left")
        self.busca = tk.Entry(topo, font=T.FONT_BODY)
        self.busca.pack(side="left", fill="x", expand=True, padx=(6, 6))
        self.busca.bind("<Return>", lambda _e: self.atualizar())
        tk.Button(topo, text="Buscar", command=self.atualizar,
                  font=T.FONT_BUTTON, bg=T.BROWN, fg=T.WHITE,
                  padx=10).pack(side="left")
        self.tabela = Tabela(self, colunas, altura=18)
        self.tabela.pack(fill="both", expand=True, padx=10)
        self.tabela.tree.bind("<Double-Button-1>",
                              lambda _e: self.editar_selecionado())
        botoes = tk.Frame(self, bg=T.CREAM)
        botoes.pack(fill="x", padx=10, pady=8)
        self.botoes = botoes
        tk.Button(botoes, text="Novo", command=self.novo,
                  font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
                  padx=16, pady=6).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Editar", command=self.editar_selecionado,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=16, pady=6).pack(side="left", padx=(0, 6))
        tk.Button(botoes, text="Excluir", command=self.excluir_selecionado,
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.RED,
                  padx=16, pady=6).pack(side="left")
        self._botoes_extras()
        self.atualizar()

    def _botoes_extras(self):
        """Botões extras da aba (sobrescrito por abas que precisam)."""

    def atualizar(self):
        raise NotImplementedError

    def novo(self):
        raise NotImplementedError

    def editar_selecionado(self):
        raise NotImplementedError

    def excluir_selecionado(self):
        raise NotImplementedError


def _formulario(parent, titulo, campos, valores=None, largura=480,
               altura=520):
    """Modal de formulário genérico.

    ``campos``: lista de (chave, rótulo, tipo) onde tipo é 'texto', 'numero',
    'dinheiro', 'check' ou 'combo' (nesse caso a tupla tem 4º item: opções).
    Devolve dict com os valores digitados ou None (cancelado).
    """
    janela = modal(parent, titulo, largura, altura)
    entradas = {}
    for campo in campos:
        chave, rotulo, tipo = campo[0], campo[1], campo[2]
        if tipo == "check":
            var = tk.BooleanVar(value=bool((valores or {}).get(chave, False)))
            tk.Checkbutton(janela, text=rotulo, variable=var, bg=T.CREAM,
                           fg=T.TEXT, font=T.FONT_BODY).pack(
                               anchor="w", padx=16, pady=3)
            entradas[chave] = var
            continue
        entrada = linha_campo(janela, rotulo)
        if tipo == "combo":
            opcoes = campo[3]
            combo = ttk.Combobox(janela, values=list(opcoes),
                                 font=T.FONT_BODY, state="readonly")
            entrada.destroy()
            combo.pack(fill="x", padx=16, pady=3)
            entradas[chave] = combo
            if valores and valores.get(chave) in opcoes:
                combo.set(valores[chave])
            elif opcoes:
                combo.set(opcoes[0])
            continue
        if valores and valores.get(chave) is not None:
            entrada.insert(0, str(valores[chave]))
        entradas[chave] = entrada
    resultado = {"valores": None}

    def _ok():
        valores_out = {}
        try:
            for campo in campos:
                chave, _rotulo, tipo = campo[0], campo[1], campo[2]
                widget = entradas[chave]
                if tipo == "check":
                    valores_out[chave] = bool(widget.get())
                elif tipo == "combo":
                    valores_out[chave] = widget.get()
                elif tipo == "dinheiro":
                    valores_out[chave] = parse_brl(widget.get() or "0")
                elif tipo == "numero":
                    valores_out[chave] = parse_numero(widget.get() or "0")
                else:
                    valores_out[chave] = widget.get().strip()
        except ValueError as exc:
            erro(janela, exc)
            return
        resultado["valores"] = valores_out
        janela.destroy()

    rodape = tk.Frame(janela, bg=T.CREAM)
    rodape.pack(fill="x", padx=16, pady=(14, 0))
    tk.Button(rodape, text="Cancelar", command=janela.destroy,
              font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
              padx=14, pady=6).pack(side="right", padx=4)
    tk.Button(rodape, text="Salvar", command=_ok,
              font=T.FONT_BUTTON, bg=T.GOLD, fg=T.BROWN_DARK,
              padx=14, pady=6).pack(side="right", padx=4)
    janela.wait_window()
    return resultado["valores"]


# ---------------------------------------------------------------------------
# Produtos
# ---------------------------------------------------------------------------

class ProdutosTab(_AbaBase):
    def __init__(self, parent, conn, user):
        super().__init__(parent, conn, user, [
            ("id", "ID", 50, "e"), ("nome", "Nome", 260, "w"),
            ("codigo", "Código", 130, "w"), ("categoria", "Categoria", 120, "w"),
            ("unidade", "Unid.", 60, "w"), ("preco", "Preço venda", 110, "e"),
            ("estoque", "Estoque", 90, "e")])

    def _botoes_extras(self):
        tk.Button(self.botoes, text="Importar Excel",
                  command=lambda: abrir_importacao(
                      self, self.conn, self.user, on_done=self.atualizar),
                  font=T.FONT_BUTTON, bg=T.WHITE, fg=T.BROWN,
                  padx=16, pady=6).pack(side="left", padx=(0, 6))

    def atualizar(self):
        termo = f"%{self.busca.get().strip()}%"
        linhas = self.conn.execute(
            "SELECT * FROM products WHERE active = 1"
            " AND (name LIKE ? OR barcode LIKE ?) ORDER BY name",
            (termo, termo)).fetchall()
        self.tabela.limpar()
        for p in linhas:
            self.tabela.adicionar((
                p["id"], p["name"], p["barcode"] or "", p["category"] or "",
                p["unit"], brl(p["sale_price"]), f"{p['stock']:g}"))

    def _valores_produto(self, linha):
        return {
            "name": linha["name"], "barcode": linha["barcode"] or "",
            "category": linha["category"] or "", "unit": linha["unit"],
            "cost_price": f"{linha['cost_price']:.2f}".replace(".", ","),
            "sale_price": f"{linha['sale_price']:.2f}".replace(".", ","),
            "stock": f"{linha['stock']:g}".replace(".", ","),
            "min_stock": f"{linha['min_stock']:g}".replace(".", ","),
            "bulk": bool(linha["bulk"]), "active": bool(linha["active"]),
        }

    def novo(self):
        try:
            services.require_permission(self.user, "produto.cadastrar")
        except PermissionError as exc:
            erro(self, exc)
            return
        valores = _formulario(self, "Novo produto", [
            ("name", "Nome", "texto"),
            ("barcode", "Código de barras", "texto"),
            ("category", "Categoria", "texto"),
            ("unit", "Unidade", "combo", UNIDADES),
            ("cost_price", "Preço de custo (R$)", "dinheiro"),
            ("sale_price", "Preço de venda (R$)", "dinheiro"),
            ("stock", "Estoque inicial", "numero"),
            ("min_stock", "Estoque mínimo", "numero"),
            ("bulk", "Venda a granel (por kg)", "check"),
            ("active", "Ativo", "check"),
        ], valores={"active": True})
        if valores is None:
            return
        self._salvar(None, valores)

    def editar_selecionado(self):
        sel = self.tabela.selecionado()
        if sel is None:
            aviso(self, "Selecione um produto.")
            return
        try:
            services.require_permission(self.user, "produto.editar")
        except PermissionError as exc:
            erro(self, exc)
            return
        linha = self.conn.execute("SELECT * FROM products WHERE id = ?",
                                  (sel[0],)).fetchone()
        valores = _formulario(self, "Editar produto", [
            ("name", "Nome", "texto"),
            ("barcode", "Código de barras", "texto"),
            ("category", "Categoria", "texto"),
            ("unit", "Unidade", "combo", UNIDADES),
            ("cost_price", "Preço de custo (R$)", "dinheiro"),
            ("sale_price", "Preço de venda (R$)", "dinheiro"),
            ("stock", "Estoque", "numero"),
            ("min_stock", "Estoque mínimo", "numero"),
            ("bulk", "Venda a granel (por kg)", "check"),
            ("active", "Ativo", "check"),
        ], valores=self._valores_produto(linha))
        if valores is None:
            return
        self._salvar(linha["id"], valores)

    def _salvar(self, produto_id, valores):
        custo, venda = valores["cost_price"], valores["sale_price"]
        if venda < custo:
            aviso(self, "Atenção: preço de venda abaixo do custo "
                        "(margem negativa).")
        try:
            if produto_id is None:
                services.create_product(self.conn, self.user, valores)
            else:
                services.update_product(self.conn, self.user, produto_id,
                                        valores)
        except Exception as exc:
            tratar_erro(self, exc)
            return
        margem = ((venda - custo) / venda * 100) if venda else 0
        info(self, f"Produto salvo. Margem: {margem:.1f}% sobre o preço "
                   f"de venda.")
        self.atualizar()

    def excluir_selecionado(self):
        sel = self.tabela.selecionado()
        if sel is None:
            aviso(self, "Selecione um produto.")
            return
        try:
            services.require_permission(self.user, "produto.editar")
        except PermissionError as exc:
            erro(self, exc)
            return
        if confirmar(self, f"Excluir o produto '{sel[1]}'?\n"
                           "(O produto é desativado, não apagado.)",
                     "Excluir produto"):
            try:
                services.desativar_produto(self.conn, self.user, sel[0])
            except Exception as exc:
                tratar_erro(self, exc)
                return
            self.atualizar()


# ---------------------------------------------------------------------------
# Clientes
# ---------------------------------------------------------------------------

class ClientesTab(_AbaBase):
    def __init__(self, parent, conn, user):
        super().__init__(parent, conn, user, [
            ("id", "ID", 50, "e"), ("nome", "Nome", 260, "w"),
            ("cpf", "CPF/CNPJ", 150, "w"), ("telefone", "Telefone", 130, "w"),
            ("limite", "Limite fiado", 110, "e")])

    def atualizar(self):
        termo = f"%{self.busca.get().strip()}%"
        linhas = self.conn.execute(
            "SELECT * FROM customers WHERE active = 1 AND name LIKE ?"
            " ORDER BY name", (termo,)).fetchall()
        self.tabela.limpar()
        for c in linhas:
            self.tabela.adicionar((
                c["id"], c["name"], c["cpf_cnpj"] or "", c["phone"] or "",
                brl(c["credit_limit"])))

    def novo(self):
        try:
            services.require_permission(self.user, "cliente.cadastrar")
        except PermissionError as exc:
            erro(self, exc)
            return
        valores = _formulario(self, "Novo cliente", [
            ("name", "Nome", "texto"), ("cpf_cnpj", "CPF/CNPJ", "texto"),
            ("phone", "Telefone", "texto"), ("address", "Endereço", "texto"),
            ("credit_limit", "Limite de fiado (R$)", "dinheiro"),
            ("active", "Ativo", "check"),
        ], valores={"active": True})
        if valores is None:
            return
        self._salvar(None, valores)

    def editar_selecionado(self):
        sel = self.tabela.selecionado()
        if sel is None:
            aviso(self, "Selecione um cliente.")
            return
        linha = self.conn.execute("SELECT * FROM customers WHERE id = ?",
                                  (sel[0],)).fetchone()
        valores = _formulario(self, "Editar cliente", [
            ("name", "Nome", "texto"), ("cpf_cnpj", "CPF/CNPJ", "texto"),
            ("phone", "Telefone", "texto"), ("address", "Endereço", "texto"),
            ("credit_limit", "Limite de fiado (R$)", "dinheiro"),
            ("active", "Ativo", "check"),
        ], valores={
            "name": linha["name"], "cpf_cnpj": linha["cpf_cnpj"] or "",
            "phone": linha["phone"] or "", "address": linha["address"] or "",
            "credit_limit": f"{linha['credit_limit']:.2f}".replace(".", ","),
            "active": bool(linha["active"])})
        if valores is None:
            return
        self._salvar(linha["id"], valores)

    def _salvar(self, cliente_id, valores):
        try:
            if cliente_id is None:
                services.create_customer(self.conn, self.user, valores)
            else:
                services.update_customer(self.conn, self.user, cliente_id,
                                         valores)
        except Exception as exc:
            tratar_erro(self, exc)
            return
        self.atualizar()

    def excluir_selecionado(self):
        sel = self.tabela.selecionado()
        if sel is None:
            aviso(self, "Selecione um cliente.")
            return
        if confirmar(self, f"Excluir o cliente '{sel[1]}'?\n"
                           "(O cliente é desativado, não apagado.)",
                     "Excluir cliente"):
            try:
                services.desativar_cliente(self.conn, self.user, sel[0])
            except Exception as exc:
                tratar_erro(self, exc)
                return
            self.atualizar()


# ---------------------------------------------------------------------------
# Fornecedores
# ---------------------------------------------------------------------------

class FornecedoresTab(_AbaBase):
    def __init__(self, parent, conn, user):
        super().__init__(parent, conn, user, [
            ("id", "ID", 50, "e"), ("nome", "Nome", 280, "w"),
            ("cnpj", "CNPJ", 170, "w"), ("telefone", "Telefone", 130, "w"),
            ("email", "E-mail", 220, "w")])

    def atualizar(self):
        termo = f"%{self.busca.get().strip()}%"
        linhas = self.conn.execute(
            "SELECT * FROM suppliers WHERE active = 1 AND name LIKE ?"
            " ORDER BY name", (termo,)).fetchall()
        self.tabela.limpar()
        for f in linhas:
            self.tabela.adicionar((
                f["id"], f["name"], f["cnpj"] or "", f["phone"] or "",
                f["email"] or ""))

    def novo(self):
        valores = _formulario(self, "Novo fornecedor", [
            ("name", "Nome", "texto"), ("cnpj", "CNPJ", "texto"),
            ("phone", "Telefone", "texto"), ("email", "E-mail", "texto"),
        ])
        if valores is None:
            return
        self._salvar(None, valores)

    def editar_selecionado(self):
        sel = self.tabela.selecionado()
        if sel is None:
            aviso(self, "Selecione um fornecedor.")
            return
        linha = self.conn.execute("SELECT * FROM suppliers WHERE id = ?",
                                  (sel[0],)).fetchone()
        valores = _formulario(self, "Editar fornecedor", [
            ("name", "Nome", "texto"), ("cnpj", "CNPJ", "texto"),
            ("phone", "Telefone", "texto"), ("email", "E-mail", "texto"),
        ], valores={"name": linha["name"], "cnpj": linha["cnpj"] or "",
                    "phone": linha["phone"] or "",
                    "email": linha["email"] or ""})
        if valores is None:
            return
        self._salvar(linha["id"], valores)

    def _salvar(self, fornecedor_id, valores):
        try:
            if fornecedor_id is None:
                services.create_supplier(self.conn, self.user, valores)
            else:
                services.update_supplier(self.conn, self.user, fornecedor_id,
                                         valores)
        except Exception as exc:
            tratar_erro(self, exc)
            return
        self.atualizar()

    def excluir_selecionado(self):
        sel = self.tabela.selecionado()
        if sel is None:
            aviso(self, "Selecione um fornecedor.")
            return
        if confirmar(self, f"Excluir o fornecedor '{sel[1]}'?\n"
                           "(O fornecedor é desativado, não apagado.)",
                     "Excluir fornecedor"):
            try:
                services.desativar_fornecedor(self.conn, self.user, sel[0])
            except Exception as exc:
                tratar_erro(self, exc)
                return
            self.atualizar()


# ---------------------------------------------------------------------------
# Usuários
# ---------------------------------------------------------------------------

class UsuariosTab(_AbaBase):
    def __init__(self, parent, conn, user):
        super().__init__(parent, conn, user, [
            ("id", "ID", 50, "e"), ("nome", "Nome", 240, "w"),
            ("login", "Login", 140, "w"), ("papel", "Papel", 130, "w"),
            ("ativo", "Ativo", 70, "w")])

    def _exigir_permissao(self):
        try:
            services.require_permission(self.user, "usuario.gerenciar")
        except PermissionError as exc:
            erro(self, exc)
            return False
        return True

    def atualizar(self):
        linhas = self.conn.execute(
            "SELECT * FROM users ORDER BY name").fetchall()
        self.tabela.limpar()
        for u in linhas:
            self.tabela.adicionar((
                u["id"], u["name"], u["username"], u["role"],
                "Sim" if u["active"] else "Não"))

    def novo(self):
        if not self._exigir_permissao():
            return
        valores = _formulario(self, "Novo usuário", [
            ("name", "Nome", "texto"), ("username", "Login", "texto"),
            ("pin", "PIN (4 dígitos)", "texto"),
            ("role", "Papel", "combo", PAPEIS),
            ("active", "Ativo", "check"),
        ], valores={"active": True})
        if valores is None:
            return
        if not valores["pin"]:
            erro(self, "Informe o PIN do novo usuário.")
            return
        self._salvar(None, valores)

    def editar_selecionado(self):
        if not self._exigir_permissao():
            return
        sel = self.tabela.selecionado()
        if sel is None:
            aviso(self, "Selecione um usuário.")
            return
        linha = self.conn.execute("SELECT * FROM users WHERE id = ?",
                                  (sel[0],)).fetchone()
        valores = _formulario(self, "Editar usuário", [
            ("name", "Nome", "texto"), ("username", "Login", "texto"),
            ("pin", "PIN (vazio = manter o atual)", "texto"),
            ("role", "Papel", "combo", PAPEIS),
            ("active", "Ativo", "check"),
        ], valores={"name": linha["name"], "username": linha["username"],
                    "role": linha["role"], "active": bool(linha["active"])})
        if valores is None:
            return
        self._salvar(linha["id"], valores, pin_atual=linha["pin_hash"])

    def _salvar(self, usuario_id, valores, pin_atual=None):
        try:
            if usuario_id is None:
                services.create_user(self.conn, self.user, valores)
            else:
                services.update_user(self.conn, self.user, usuario_id,
                                     valores)
        except Exception as exc:
            tratar_erro(self, exc)
            return
        self.atualizar()

    def excluir_selecionado(self):
        if not self._exigir_permissao():
            return
        sel = self.tabela.selecionado()
        if sel is None:
            aviso(self, "Selecione um usuário.")
            return
        if sel[2] == "admin":
            erro(self, "O usuário admin não pode ser desativado.")
            return
        if confirmar(self, f"Desativar o usuário '{sel[1]}' ({sel[2]})?",
                     "Desativar usuário"):
            try:
                services.desativar_usuario(self.conn, self.user, sel[0])
            except Exception as exc:
                tratar_erro(self, exc)
                return
            self.atualizar()
