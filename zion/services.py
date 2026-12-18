"""Regras de negócio do Zion System (somente stdlib).

Todas as funções recebem ``conn`` como primeiro argumento e levantam
``PermissionError`` ou ``ValueError`` com mensagem em pt-BR quando uma regra
é violada. Valores monetários são floats em reais, arredondados a 2 casas
em cada operação. Datas no banco: ISO ``YYYY-MM-DD HH:MM:SS``.
"""

from __future__ import annotations

import math
import re
import sqlite3

from . import config as config_mod
from . import import_products as import_products_mod
from . import observability
from . import sync as sync_mod
from .db import agora, hash_pin, hoje, verify_pin

# ---------------------------------------------------------------------------
# Permissões
# ---------------------------------------------------------------------------

TODAS_PERMISSOES = (
    "venda.criar",
    "venda.cancelar",
    "preco.alterar",
    "desconto.alto",
    "caixa.abrir",
    "caixa.fechar",
    "caixa.sangria",
    "financeiro.ver",
    "financeiro.lancar",
    "produto.cadastrar",
    "produto.editar",
    "estoque.ajustar",
    "cliente.cadastrar",
    "usuario.gerenciar",
    "config.alterar",
    "nfce.emitir",
    "nfce.cancelar",
    "relatorio.ver",
)

ROLE_PERMISSIONS = {
    "administrador": frozenset(TODAS_PERMISSOES),
    "gerente": frozenset(p for p in TODAS_PERMISSOES if p != "usuario.gerenciar"),
    "caixa": frozenset(
        [
            "venda.criar",
            "caixa.abrir",
            "caixa.fechar",
            "cliente.cadastrar",
            "relatorio.ver",
        ]
    ),
    "estoque": frozenset(
        [
            "produto.cadastrar",
            "produto.editar",
            "estoque.ajustar",
            "relatorio.ver",
        ]
    ),
}

METODOS_PAGAMENTO = ("dinheiro", "pix", "debito", "credito", "fiado")

# Movimentações de caixa (sangria/suprimento) não são resultado do negócio:
# não entram no DRE como receita/despesa.
_CATEGORIA_CAIXA = "Caixa"


# ---------------------------------------------------------------------------
# Utilidades internas
# ---------------------------------------------------------------------------

def _linha_para_dict(linha) -> dict | None:
    """Converte uma linha sqlite3.Row em dict (ou None)."""
    return dict(linha) if linha is not None else None


def _arredondar(valor: float) -> float:
    """Arredonda um valor monetário para 2 casas decimais."""
    return round(float(valor), 2)


def _buscar_usuario(conn, user_id: int) -> dict | None:
    linha = conn.execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    return _linha_para_dict(linha)


def _buscar_produto(conn, product_id: int) -> dict | None:
    linha = conn.execute(
        "SELECT * FROM products WHERE id = ?", (product_id,)
    ).fetchone()
    return _linha_para_dict(linha)


def _buscar_caixa(conn, register_id: int) -> dict | None:
    linha = conn.execute(
        "SELECT * FROM cash_registers WHERE id = ?", (register_id,)
    ).fetchone()
    return _linha_para_dict(linha)


# ---------------------------------------------------------------------------
# Autenticação e permissões
# ---------------------------------------------------------------------------

def authenticate(conn, username: str, pin: str) -> dict | None:
    """Autentica um usuário ativo pelo username + PIN.

    Retorna dict com ``id``, ``name``, ``username`` e ``role``,
    ou None se o usuário não existir, estiver inativo ou o PIN estiver errado.
    """
    linha = conn.execute(
        "SELECT * FROM users WHERE username = ? AND active = 1", (username,)
    ).fetchone()
    if linha is None:
        return None
    if not verify_pin(pin, linha["pin_hash"]):
        return None
    return {
        "id": linha["id"],
        "name": linha["name"],
        "username": linha["username"],
        "role": linha["role"],
    }


def has_permission(user: dict, perm: str) -> bool:
    """Verifica se o usuário tem a permissão.

    ``user`` pode ser um dict com ``'role'`` (permissões do papel) ou com
    ``'permissions'`` (lista/set explícito de permissões, que prevalece).
    """
    if not user:
        return False
    permissoes = user.get("permissions")
    if permissoes is not None:
        return perm in permissoes
    papel = user.get("role")
    return perm in ROLE_PERMISSIONS.get(papel, frozenset())


def require_permission(user: dict, perm: str) -> None:
    """Levanta PermissionError se o usuário não tiver a permissão."""
    if not has_permission(user, perm):
        nome = (user or {}).get("name") or (user or {}).get("username") or "usuário"
        raise PermissionError(
            f"Usuário {nome} não tem permissão para '{perm}'."
        )


# ---------------------------------------------------------------------------
# Auditoria
# ---------------------------------------------------------------------------

def log_audit(conn, user_id, action: str, detail: str = "") -> None:
    """Registra uma linha no audit_log (sem commit; quem chama confirma)."""
    conn.execute(
        "INSERT INTO audit_log (user_id, action, detail, created_at)"
        " VALUES (?, ?, ?, ?)",
        (user_id, action, detail, agora()),
    )


def _enfileirar_sync(conn, entidade: str, local_id: int, operacao: str,
                     payload: dict) -> None:
    """Coloca uma mudança na fila de sincronização, sem nunca quebrar
    a operação da loja: qualquer falha aqui é engolida (a fila é
    melhor esforço; o dado local já está gravado e correto)."""
    try:
        sync_mod.enfileirar(conn, entidade, local_id, operacao, payload)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Guardrails de dados — validação centralizada de entrada
#
# Toda validação de cadastro passa por aqui (produtos, clientes,
# fornecedores, usuários e NFC-e) e levanta ValueError com mensagem em
# pt-BR. A UI chama as funções create_*/update_* abaixo, que validam
# antes de gravar; a importação de planilha usa a validação de produto
# indiretamente (classify/normalize já rejeitam linhas inválidas).
# Regras: preços, quantidades, estoque e limites nunca negativos; CPF/CNPJ
# com dígitos verificadores válidos quando informados; e-mail com formato
# válido quando informado; PIN com 4 a 8 dígitos.
# ---------------------------------------------------------------------------

_UNIDADES_VALIDAS = ("kg", "un", "pct", "g")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _so_digitos(texto) -> str:
    """Só os dígitos de um texto (CPF/CNPJ formatado vira só números)."""
    return "".join(ch for ch in str(texto or "") if ch.isdigit())


def _digito_verificador(digitos: str, pesos) -> str:
    soma = sum(int(d) * p for d, p in zip(digitos, pesos))
    resto = soma % 11
    return "0" if resto < 2 else str(11 - resto)


def validar_cpf(valor) -> str:
    """Valida um CPF e devolve os 11 dígitos (ou levanta ValueError)."""
    digitos = _so_digitos(valor)
    if len(digitos) != 11 or len(set(digitos)) == 1:
        raise ValueError(
            "CPF inválido: informe 11 dígitos (ex.: 529.982.247-25).")
    if (_digito_verificador(digitos[:9], range(10, 1, -1)) != digitos[9]
            or _digito_verificador(digitos[:10], range(11, 1, -1))
            != digitos[10]):
        raise ValueError(
            "CPF inválido: dígitos verificadores não conferem.")
    return digitos


def validar_cnpj(valor) -> str:
    """Valida um CNPJ e devolve os 14 dígitos (ou levanta ValueError)."""
    digitos = _so_digitos(valor)
    if len(digitos) != 14 or len(set(digitos)) == 1:
        raise ValueError(
            "CNPJ inválido: informe 14 dígitos (ex.: 11.222.333/0001-81).")
    if (_digito_verificador(digitos[:12], (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2))
            != digitos[12]
            or _digito_verificador(
                digitos[:13], (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2))
            != digitos[13]):
        raise ValueError(
            "CNPJ inválido: dígitos verificadores não conferem.")
    return digitos


def validar_cpf_cnpj(valor) -> str:
    """Valida CPF (11 dígitos) ou CNPJ (14 dígitos) e devolve os dígitos."""
    digitos = _so_digitos(valor)
    if len(digitos) == 11:
        return validar_cpf(digitos)
    if len(digitos) == 14:
        return validar_cnpj(digitos)
    raise ValueError(
        "CPF/CNPJ inválido: informe 11 dígitos (CPF) ou 14 (CNPJ).")


def validar_email(valor) -> str:
    """Valida um e-mail e devolve sem espaços (ou levanta ValueError)."""
    email = str(valor or "").strip()
    if not _EMAIL_RE.match(email):
        raise ValueError(
            f"E-mail inválido: '{email}'. Informe um e-mail como"
            " loja@exemplo.com.")
    return email


def _exigir_texto(valor, rotulo: str) -> str:
    """Texto obrigatório, sem espaços nas pontas (ou ValueError)."""
    texto = str(valor or "").strip()
    if not texto:
        raise ValueError(f"O {rotulo} é obrigatório.")
    return texto


def _numero_nao_negativo(valor, rotulo: str, permitir_zero: bool = True) -> float:
    """Número válido e nunca negativo (ou ValueError com o rótulo)."""
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        raise ValueError(f"O {rotulo} deve ser um número válido.")
    if not math.isfinite(numero):
        raise ValueError(f"O {rotulo} deve ser um número válido.")
    if numero < 0 or (not permitir_zero and numero <= 0):
        limite = "maior que zero" if not permitir_zero else "maior ou igual a zero"
        raise ValueError(f"O {rotulo} deve ser {limite}.")
    return numero


def validar_pin(pin, obrigatorio: bool = True) -> str:
    """Valida um PIN: 4 a 8 dígitos numéricos (ou ValueError).

    Com ``obrigatorio=False`` e PIN vazio, devolve "" (manter o atual,
    usado na edição de usuário).
    """
    texto = str(pin or "").strip()
    if not texto:
        if obrigatorio:
            raise ValueError("Informe o PIN do usuário (4 a 8 dígitos).")
        return ""
    if not texto.isdigit() or not 4 <= len(texto) <= 8:
        raise ValueError(
            "PIN inválido: use de 4 a 8 dígitos numéricos.")
    return texto


def validar_produto(dados: dict, conn=None, produto_id=None) -> dict:
    """Valida os dados de um produto e devolve o dict normalizado.

    Com ``conn``, verifica se o código de barras já existe em outro
    produto. Preços, estoque e estoque mínimo nunca negativos; unidade
    em {'kg', 'un', 'pct', 'g'}; nome obrigatório.
    """
    dados = dados or {}
    nome = _exigir_texto(dados.get("name"), "nome do produto")
    unidade = str(dados.get("unit") or "un").strip()
    if unidade not in _UNIDADES_VALIDAS:
        raise ValueError(
            f"Unidade inválida: '{unidade}'. Use kg, un, pct ou g.")
    barcode = str(dados.get("barcode") or "").strip() or None
    custo = _numero_nao_negativo(dados.get("cost_price", 0), "preço de custo")
    venda = _numero_nao_negativo(dados.get("sale_price", 0), "preço de venda")
    estoque = _numero_nao_negativo(dados.get("stock", 0), "estoque")
    minimo = _numero_nao_negativo(dados.get("min_stock", 0), "estoque mínimo")
    if conn is not None and barcode:
        outro = conn.execute(
            "SELECT id FROM products WHERE barcode = ? AND active = 1"
            + (" AND id != ?" if produto_id is not None else ""),
            (barcode,) + ((produto_id,) if produto_id is not None else ()),
        ).fetchone()
        if outro is not None:
            raise ValueError(
                "Já existe um produto ativo com este código de barras.")
    return {
        "name": nome,
        "barcode": barcode,
        "category": str(dados.get("category") or "").strip(),
        "unit": unidade,
        "cost_price": _arredondar(custo),
        "sale_price": _arredondar(venda),
        "stock": estoque,
        "min_stock": minimo,
        "bulk": bool(dados.get("bulk")),
        "active": bool(dados.get("active", True)),
    }


def validar_cliente(dados: dict) -> dict:
    """Valida os dados de um cliente e devolve o dict normalizado."""
    dados = dados or {}
    nome = _exigir_texto(dados.get("name"), "nome do cliente")
    cpf_cnpj = str(dados.get("cpf_cnpj") or "").strip()
    if cpf_cnpj:
        cpf_cnpj = validar_cpf_cnpj(cpf_cnpj)
    limite = _numero_nao_negativo(
        dados.get("credit_limit", 0), "limite de fiado")
    return {
        "name": nome,
        "cpf_cnpj": cpf_cnpj or None,
        "phone": str(dados.get("phone") or "").strip(),
        "address": str(dados.get("address") or "").strip(),
        "credit_limit": _arredondar(limite),
        "active": bool(dados.get("active", True)),
    }


def validar_fornecedor(dados: dict) -> dict:
    """Valida os dados de um fornecedor e devolve o dict normalizado."""
    dados = dados or {}
    nome = _exigir_texto(dados.get("name"), "nome do fornecedor")
    cnpj = str(dados.get("cnpj") or "").strip()
    if cnpj:
        cnpj = validar_cnpj(cnpj)
    email = str(dados.get("email") or "").strip()
    if email:
        email = validar_email(email)
    return {
        "name": nome,
        "cnpj": cnpj or None,
        "phone": str(dados.get("phone") or "").strip(),
        "email": email or None,
    }


def validar_usuario(dados: dict, conn=None, usuario_id=None,
                    pin_obrigatorio: bool = True) -> dict:
    """Valida os dados de um usuário e devolve o dict normalizado.

    Login sem espaços e sem caracteres especiais; papel em
    {'administrador', 'gerente', 'caixa', 'estoque'}; PIN de 4 a 8
    dígitos (obrigatório na criação, opcional na edição — vazio mantém
    o atual). Com ``conn``, verifica se o login já existe em outro
    usuário.
    """
    dados = dados or {}
    nome = _exigir_texto(dados.get("name"), "nome do usuário")
    login = str(dados.get("username") or "").strip()
    if not login:
        raise ValueError("O login do usuário é obrigatório.")
    if " " in login or not re.fullmatch(r"[A-Za-z0-9_.\-]+", login):
        raise ValueError(
            "Login inválido: use só letras, números, ponto, hífen ou"
            " sublinhado, sem espaços.")
    papel = str(dados.get("role") or "").strip()
    if papel not in ROLE_PERMISSIONS:
        raise ValueError(
            f"Papel inválido: '{papel}'. Use administrador, gerente,"
            " caixa ou estoque.")
    pin = validar_pin(dados.get("pin"), obrigatorio=pin_obrigatorio)
    if conn is not None:
        outro = conn.execute(
            "SELECT id FROM users WHERE username = ?"
            + (" AND id != ?" if usuario_id is not None else ""),
            (login,) + ((usuario_id,) if usuario_id is not None else ()),
        ).fetchone()
        if outro is not None:
            raise ValueError(
                f"Já existe um usuário com o login '{login}'.")
    return {
        "name": nome,
        "username": login,
        "role": papel,
        "pin": pin,
        "active": bool(dados.get("active", True)),
    }


def validar_emitente_nfce(emitente: dict, exigir_cnpj: bool = False) -> dict:
    """Valida os dados do emitente da NFC-e e devolve o dict normalizado.

    Em homologação/demonstração o CNPJ é opcional, mas quando informado
    precisa ser válido; em produção (``exigir_cnpj=True``) ele é
    obrigatório, assim como o nome. UF em 2 letras (padrão RJ).
    """
    emitente = emitente or {}
    cnpj = str(emitente.get("cnpj") or "").strip()
    if cnpj and _so_digitos(cnpj) != "0" * 14:
        cnpj = validar_cnpj(cnpj)
    elif exigir_cnpj:
        raise ValueError(
            "CNPJ do emitente é obrigatório para emitir NFC-e em produção.")
    elif cnpj:
        cnpj = ""
    nome = str(emitente.get("nome") or "").strip()
    if exigir_cnpj and not nome:
        raise ValueError("O nome do emitente é obrigatório para a NFC-e.")
    uf = str(emitente.get("uf") or "RJ").strip().upper()
    if len(uf) != 2 or not uf.isalpha():
        raise ValueError("UF do emitente inválida: use 2 letras (ex.: RJ).")
    return {
        "cnpj": cnpj,
        "nome": nome or "Garcia Rações",
        "ie": str(emitente.get("ie") or "").strip(),
        "uf": uf,
        "endereco": str(emitente.get("endereco") or "").strip(),
    }


def validar_nfce_emissao(venda: dict, emitente: dict, ambiente: str,
                         numero=None, serie=None) -> dict:
    """Valida uma emissão de NFC-e antes de chamar o provedor.

    Exige venda com total maior que zero e ao menos um item, ambiente em
    {'homologacao', 'producao'}, número >= 1 e série entre 1 e 999.
    Em produção, o emitente precisa de CNPJ válido (ver
    ``validar_emitente_nfce``); em homologação/demonstração, o CNPJ é
    validado só quando informado. Devolve o emitente normalizado.
    """
    venda = venda or {}
    if ambiente not in ("homologacao", "producao"):
        raise ValueError(
            f"Ambiente de NFC-e inválido: '{ambiente}'. Use homologacao"
            " ou producao.")
    total = _numero_nao_negativo(
        venda.get("total", 0), "total da venda", permitir_zero=False)
    if not venda.get("items"):
        raise ValueError(
            "A NFC-e precisa de ao menos um item na venda.")
    if numero is not None and int(numero) < 1:
        raise ValueError("O número da NFC-e deve ser maior que zero.")
    if serie is not None and not 1 <= int(serie) <= 999:
        raise ValueError("A série da NFC-e deve estar entre 1 e 999.")
    return validar_emitente_nfce(emitente, exigir_cnpj=(ambiente == "producao"))


# ---------------------------------------------------------------------------
# Cadastros — criação/edição com validação e auditoria
# ---------------------------------------------------------------------------

@observability.observado("produto.criar")
def create_product(conn, user: dict, dados: dict) -> dict:
    """Cria um produto (exige ``produto.cadastrar``; valida os dados)."""
    require_permission(user, "produto.cadastrar")
    valido = validar_produto(dados, conn=conn)
    cursor = conn.execute(
        "INSERT INTO products (name, barcode, category, unit, cost_price,"
        " sale_price, stock, min_stock, bulk, active, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (valido["name"], valido["barcode"], valido["category"],
         valido["unit"], valido["cost_price"], valido["sale_price"],
         valido["stock"], valido["min_stock"],
         1 if valido["bulk"] else 0, 1 if valido["active"] else 0,
         agora(), agora()),
    )
    log_audit(conn, user["id"], "produto.criar",
              f"Produto '{valido['name']}' criado (id {cursor.lastrowid}).")
    conn.commit()
    produto = _buscar_produto(conn, cursor.lastrowid)
    _enfileirar_sync(conn, "produto", produto["id"], "criar",
                     sync_mod.payload_produto(produto))
    return produto


@observability.observado("produto.editar")
def update_product(conn, user: dict, product_id: int, dados: dict) -> dict:
    """Edita um produto (exige ``produto.editar``; valida os dados)."""
    require_permission(user, "produto.editar")
    produto = _buscar_produto(conn, product_id)
    if produto is None:
        raise ValueError(f"Produto {product_id} não encontrado.")
    valido = validar_produto(dados, conn=conn, produto_id=product_id)
    conn.execute(
        "UPDATE products SET name=?, barcode=?, category=?, unit=?,"
        " cost_price=?, sale_price=?, stock=?, min_stock=?, bulk=?,"
        " active=?, updated_at=? WHERE id=?",
        (valido["name"], valido["barcode"], valido["category"],
         valido["unit"], valido["cost_price"], valido["sale_price"],
         valido["stock"], valido["min_stock"],
         1 if valido["bulk"] else 0, 1 if valido["active"] else 0,
         agora(), product_id),
    )
    log_audit(conn, user["id"], "produto.editar",
              f"Produto '{valido['name']}' (id {product_id}) editado.")
    conn.commit()
    produto = _buscar_produto(conn, product_id)
    _enfileirar_sync(conn, "produto", product_id, "atualizar",
                     sync_mod.payload_produto(produto))
    return produto


@observability.observado("produto.desativar")
def desativar_produto(conn, user: dict, product_id: int) -> None:
    """Desativa um produto (exige ``produto.editar``; não apaga)."""
    require_permission(user, "produto.editar")
    produto = _buscar_produto(conn, product_id)
    if produto is None:
        raise ValueError(f"Produto {product_id} não encontrado.")
    conn.execute("UPDATE products SET active = 0, updated_at = ?"
                 " WHERE id = ?", (agora(), product_id))
    log_audit(conn, user["id"], "produto.desativar",
              f"Produto '{produto['name']}' (id {product_id}) desativado.")
    conn.commit()
    _enfileirar_sync(conn, "produto", product_id, "atualizar",
                     sync_mod.payload_produto(
                         _buscar_produto(conn, product_id)))


@observability.observado("cliente.criar")
def create_customer(conn, user: dict, dados: dict) -> dict:
    """Cria um cliente (exige ``cliente.cadastrar``; valida os dados)."""
    require_permission(user, "cliente.cadastrar")
    valido = validar_cliente(dados)
    cursor = conn.execute(
        "INSERT INTO customers (name, cpf_cnpj, phone, address,"
        " credit_limit, active, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (valido["name"], valido["cpf_cnpj"], valido["phone"],
         valido["address"], valido["credit_limit"],
         1 if valido["active"] else 0, agora(), agora()),
    )
    log_audit(conn, user["id"], "cliente.criar",
              f"Cliente '{valido['name']}' criado (id {cursor.lastrowid}).")
    conn.commit()
    linha = conn.execute(
        "SELECT * FROM customers WHERE id = ?", (cursor.lastrowid,)).fetchone()
    cliente = _linha_para_dict(linha)
    _enfileirar_sync(conn, "cliente", cliente["id"], "criar",
                     sync_mod.payload_cliente(cliente))
    return cliente


@observability.observado("cliente.editar")
def update_customer(conn, user: dict, customer_id: int, dados: dict) -> dict:
    """Edita um cliente (exige ``cliente.cadastrar``; valida os dados)."""
    require_permission(user, "cliente.cadastrar")
    linha = conn.execute(
        "SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    if linha is None:
        raise ValueError(f"Cliente {customer_id} não encontrado.")
    valido = validar_cliente(dados)
    conn.execute(
        "UPDATE customers SET name=?, cpf_cnpj=?, phone=?, address=?,"
        " credit_limit=?, active=?, updated_at=? WHERE id=?",
        (valido["name"], valido["cpf_cnpj"], valido["phone"],
         valido["address"], valido["credit_limit"],
         1 if valido["active"] else 0, agora(), customer_id),
    )
    log_audit(conn, user["id"], "cliente.editar",
              f"Cliente '{valido['name']}' (id {customer_id}) editado.")
    conn.commit()
    linha = conn.execute(
        "SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    cliente = _linha_para_dict(linha)
    _enfileirar_sync(conn, "cliente", customer_id, "atualizar",
                     sync_mod.payload_cliente(cliente))
    return cliente


@observability.observado("cliente.desativar")
def desativar_cliente(conn, user: dict, customer_id: int) -> None:
    """Desativa um cliente (exige ``cliente.cadastrar``; não apaga)."""
    require_permission(user, "cliente.cadastrar")
    linha = conn.execute(
        "SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    if linha is None:
        raise ValueError(f"Cliente {customer_id} não encontrado.")
    conn.execute("UPDATE customers SET active = 0, updated_at = ?"
                 " WHERE id = ?", (agora(), customer_id))
    log_audit(conn, user["id"], "cliente.desativar",
              f"Cliente '{linha['name']}' (id {customer_id}) desativado.")
    conn.commit()
    atualizado = conn.execute(
        "SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    _enfileirar_sync(conn, "cliente", customer_id, "atualizar",
                     sync_mod.payload_cliente(_linha_para_dict(atualizado)))


@observability.observado("fornecedor.criar")
def create_supplier(conn, user: dict, dados: dict) -> dict:
    """Cria um fornecedor (valida CNPJ/e-mail; sem permissão própria —
    mantém o comportamento atual da tela de cadastros)."""
    valido = validar_fornecedor(dados)
    cursor = conn.execute(
        "INSERT INTO suppliers (name, cnpj, phone, email, active)"
        " VALUES (?, ?, ?, ?, 1)",
        (valido["name"], valido["cnpj"], valido["phone"], valido["email"]),
    )
    log_audit(conn, user["id"], "fornecedor.criar",
              f"Fornecedor '{valido['name']}' criado (id {cursor.lastrowid}).")
    conn.commit()
    linha = conn.execute(
        "SELECT * FROM suppliers WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _linha_para_dict(linha)


@observability.observado("fornecedor.editar")
def update_supplier(conn, user: dict, supplier_id: int, dados: dict) -> dict:
    """Edita um fornecedor (valida CNPJ/e-mail)."""
    valido = validar_fornecedor(dados)
    linha = conn.execute(
        "SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
    if linha is None:
        raise ValueError(f"Fornecedor {supplier_id} não encontrado.")
    conn.execute(
        "UPDATE suppliers SET name=?, cnpj=?, phone=?, email=? WHERE id=?",
        (valido["name"], valido["cnpj"], valido["phone"], valido["email"],
         supplier_id),
    )
    log_audit(conn, user["id"], "fornecedor.editar",
              f"Fornecedor '{valido['name']}' (id {supplier_id}) editado.")
    conn.commit()
    linha = conn.execute(
        "SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
    return _linha_para_dict(linha)


@observability.observado("fornecedor.desativar")
def desativar_fornecedor(conn, user: dict, supplier_id: int) -> None:
    """Desativa um fornecedor (não apaga)."""
    linha = conn.execute(
        "SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
    if linha is None:
        raise ValueError(f"Fornecedor {supplier_id} não encontrado.")
    conn.execute("UPDATE suppliers SET active = 0 WHERE id = ?",
                 (supplier_id,))
    log_audit(conn, user["id"], "fornecedor.desativar",
              f"Fornecedor '{linha['name']}' (id {supplier_id}) desativado.")
    conn.commit()


@observability.observado("usuario.criar")
def create_user(conn, user: dict, dados: dict) -> dict:
    """Cria um usuário (exige ``usuario.gerenciar``; valida login/papel/PIN)."""
    require_permission(user, "usuario.gerenciar")
    valido = validar_usuario(dados, conn=conn, pin_obrigatorio=True)
    cursor = conn.execute(
        "INSERT INTO users (name, username, pin_hash, role, active,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (valido["name"], valido["username"], hash_pin(valido["pin"]),
         valido["role"], 1 if valido["active"] else 0, agora()),
    )
    log_audit(conn, user["id"], "usuario.criar",
              f"Usuário '{valido['username']}' criado (id {cursor.lastrowid}).")
    conn.commit()
    return _buscar_usuario(conn, cursor.lastrowid)


@observability.observado("usuario.editar")
def update_user(conn, user: dict, usuario_id: int, dados: dict) -> dict:
    """Edita um usuário (exige ``usuario.gerenciar``; PIN vazio mantém o atual).

    O usuário ``admin`` não pode ser desativado nem ter o papel alterado
    (evita travar o acesso de administrador da loja).
    """
    require_permission(user, "usuario.gerenciar")
    atual = _buscar_usuario(conn, usuario_id)
    if atual is None:
        raise ValueError(f"Usuário {usuario_id} não encontrado.")
    valido = validar_usuario(dados, conn=conn, usuario_id=usuario_id,
                             pin_obrigatorio=False)
    if atual["username"] == "admin":
        if not valido["active"]:
            raise ValueError("O usuário admin não pode ser desativado.")
        if valido["role"] != atual["role"]:
            raise ValueError(
                "O papel do usuário admin não pode ser alterado.")
    if valido["pin"]:
        conn.execute(
            "UPDATE users SET name=?, username=?, pin_hash=?, role=?,"
            " active=? WHERE id=?",
            (valido["name"], valido["username"], hash_pin(valido["pin"]),
             valido["role"], 1 if valido["active"] else 0, usuario_id),
        )
    else:
        conn.execute(
            "UPDATE users SET name=?, username=?, role=?, active=?"
            " WHERE id=?",
            (valido["name"], valido["username"], valido["role"],
             1 if valido["active"] else 0, usuario_id),
        )
    log_audit(conn, user["id"], "usuario.editar",
              f"Usuário '{valido['username']}' (id {usuario_id}) editado.")
    conn.commit()
    return _buscar_usuario(conn, usuario_id)


@observability.observado("usuario.desativar")
def desativar_usuario(conn, user: dict, usuario_id: int) -> None:
    """Desativa um usuário (exige ``usuario.gerenciar``; nunca o admin)."""
    require_permission(user, "usuario.gerenciar")
    atual = _buscar_usuario(conn, usuario_id)
    if atual is None:
        raise ValueError(f"Usuário {usuario_id} não encontrado.")
    if atual["username"] == "admin":
        raise ValueError("O usuário admin não pode ser desativado.")
    conn.execute("UPDATE users SET active = 0 WHERE id = ?", (usuario_id,))
    log_audit(conn, user["id"], "usuario.desativar",
              f"Usuário '{atual['username']}' (id {usuario_id}) desativado.")
    conn.commit()


# ---------------------------------------------------------------------------
# Caixa
# ---------------------------------------------------------------------------

def get_open_cash_register(conn, user_id=None) -> dict | None:
    """Retorna o caixa aberto (o mais recente), ou None se não houver.

    Se ``user_id`` for informado, considera apenas caixas daquele usuário.
    """
    if user_id is None:
        linha = conn.execute(
            "SELECT * FROM cash_registers WHERE status = 'aberto'"
            " ORDER BY id DESC LIMIT 1"
        ).fetchone()
    else:
        linha = conn.execute(
            "SELECT * FROM cash_registers WHERE status = 'aberto'"
            " AND user_id = ? ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    return _linha_para_dict(linha)


@observability.observado("caixa.abrir")
def open_cash_register(conn, user: dict, opening_amount: float) -> dict:
    """Abre um caixa com o valor inicial (fundo de troco).

    Exige permissão ``caixa.abrir``. Não permite abrir um segundo caixa
    enquanto houver um aberto.
    """
    require_permission(user, "caixa.abrir")
    if opening_amount is None or float(opening_amount) < 0:
        raise ValueError("O valor de abertura do caixa deve ser maior ou igual a zero.")
    if get_open_cash_register(conn) is not None:
        raise ValueError("Já existe um caixa aberto.")
    cursor = conn.execute(
        "INSERT INTO cash_registers (user_id, opened_at, opening_amount, status)"
        " VALUES (?, ?, ?, 'aberto')",
        (user["id"], agora(), _arredondar(opening_amount)),
    )
    caixa = _buscar_caixa(conn, cursor.lastrowid)
    log_audit(conn, user["id"], "caixa.abrir",
              f"Caixa {caixa['id']} aberto com R$ {caixa['opening_amount']:.2f}.")
    conn.commit()
    return caixa


def _vendas_dinheiro_caixa(conn, register_id: int) -> float:
    """Total vendido em dinheiro no caixa (vendas concluídas)."""
    linha = conn.execute(
        "SELECT COALESCE(SUM(sp.amount), 0) AS total FROM sale_payments sp"
        " JOIN sales s ON s.id = sp.sale_id"
        " WHERE s.cash_register_id = ? AND s.status = 'concluida'"
        " AND sp.method = 'dinheiro'",
        (register_id,),
    ).fetchone()
    return _arredondar(linha["total"])


def _movimentos_caixa(conn, register_id: int, tipo: str) -> float:
    """Total de sangrias (despesa) ou suprimentos (receita) do caixa."""
    linha = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS total FROM finance_entries"
        " WHERE cash_register_id = ? AND category = ? AND type = ?",
        (register_id, _CATEGORIA_CAIXA, tipo),
    ).fetchone()
    return _arredondar(linha["total"])


@observability.observado("caixa.fechar")
def close_cash_register(conn, user: dict, register_id: int,
                        counted_amount: float) -> dict:
    """Fecha o caixa, calculando o valor esperado e a diferença.

    expected = abertura + vendas em dinheiro − sangrias + suprimentos.
    difference = contado − esperado. Exige permissão ``caixa.fechar``.
    """
    require_permission(user, "caixa.fechar")
    caixa = _buscar_caixa(conn, register_id)
    if caixa is None:
        raise ValueError(f"Caixa {register_id} não encontrado.")
    if caixa["status"] != "aberto":
        raise ValueError("Este caixa já está fechado.")
    if counted_amount is None or float(counted_amount) < 0:
        raise ValueError("O valor contado deve ser maior ou igual a zero.")

    esperado = _arredondar(
        caixa["opening_amount"]
        + _vendas_dinheiro_caixa(conn, register_id)
        - _movimentos_caixa(conn, register_id, "despesa")
        + _movimentos_caixa(conn, register_id, "receita")
    )
    diferenca = _arredondar(float(counted_amount) - esperado)

    conn.execute(
        "UPDATE cash_registers SET closed_at = ?, counted_amount = ?,"
        " expected_amount = ?, difference = ?, status = 'fechado' WHERE id = ?",
        (agora(), _arredondar(counted_amount), esperado, diferenca, register_id),
    )
    log_audit(conn, user["id"], "caixa.fechar",
              f"Caixa {register_id} fechado. Esperado R$ {esperado:.2f},"
              f" contado R$ {float(counted_amount):.2f},"
              f" diferença R$ {diferenca:.2f}.")
    conn.commit()
    return _buscar_caixa(conn, register_id)


@observability.observado("caixa.movimentar")
def register_cash_move(conn, user: dict, register_id: int, kind: str,
                       amount: float, reason: str = "") -> dict:
    """Registra sangria (retirada) ou suprimento (reforço) no caixa aberto.

    ``kind`` em {'sangria', 'suprimento'}. Sangria exige ``caixa.sangria``.
    Registra em finance_entries (categoria 'Caixa') e no audit_log.
    Retorna o lançamento financeiro criado.
    """
    if kind not in ("sangria", "suprimento"):
        raise ValueError("Tipo de movimentação inválido: use 'sangria' ou 'suprimento'.")
    if kind == "sangria":
        require_permission(user, "caixa.sangria")
    if amount is None or float(amount) <= 0:
        raise ValueError("O valor da movimentação deve ser maior que zero.")
    caixa = _buscar_caixa(conn, register_id)
    if caixa is None:
        raise ValueError(f"Caixa {register_id} não encontrado.")
    if caixa["status"] != "aberto":
        raise ValueError("O caixa informado não está aberto.")

    tipo = "despesa" if kind == "sangria" else "receita"
    cursor = conn.execute(
        "INSERT INTO finance_entries (type, category, description, amount,"
        " due_date, paid_date, cash_register_id, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (tipo, _CATEGORIA_CAIXA, reason or kind, _arredondar(amount),
         hoje(), hoje(), register_id, agora()),
    )
    log_audit(conn, user["id"], f"caixa.{kind}",
              f"Caixa {register_id}: {kind} de R$ {float(amount):.2f}."
              f" {reason}".strip())
    conn.commit()
    linha = conn.execute(
        "SELECT * FROM finance_entries WHERE id = ?", (cursor.lastrowid,)
    ).fetchone()
    return _linha_para_dict(linha)


# ---------------------------------------------------------------------------
# Produtos
# ---------------------------------------------------------------------------

def search_products(conn, query: str) -> list[dict]:
    """Busca produtos ativos por nome (LIKE) ou código de barras exato.

    Com ``query`` vazia, retorna todos os produtos ativos, ordenados por nome.
    """
    if query is None or str(query).strip() == "":
        linhas = conn.execute(
            "SELECT * FROM products WHERE active = 1 ORDER BY name"
        ).fetchall()
    else:
        termo = f"%{str(query).strip()}%"
        linhas = conn.execute(
            "SELECT * FROM products WHERE active = 1"
            " AND (name LIKE ? OR barcode = ?) ORDER BY name",
            (termo, str(query).strip()),
        ).fetchall()
    return [_linha_para_dict(l) for l in linhas]


def get_low_stock(conn) -> list[dict]:
    """Produtos ativos com estoque menor ou igual ao estoque mínimo."""
    linhas = conn.execute(
        "SELECT * FROM products WHERE active = 1 AND stock <= min_stock"
        " ORDER BY name"
    ).fetchall()
    return [_linha_para_dict(l) for l in linhas]


@observability.observado("estoque.ajustar")
def adjust_stock(conn, user: dict, product_id: int, qty_delta: float,
                 reason: str = "") -> dict:
    """Ajusta o estoque de um produto (entrada/saída manual).

    Exige permissão ``estoque.ajustar``. ``qty_delta`` pode ser positivo
    (entrada) ou negativo (saída). Registra stock_moves 'ajuste'.
    Retorna o produto atualizado.
    """
    require_permission(user, "estoque.ajustar")
    produto = _buscar_produto(conn, product_id)
    if produto is None:
        raise ValueError(f"Produto {product_id} não encontrado.")
    if qty_delta is None or float(qty_delta) == 0:
        raise ValueError("Informe uma quantidade diferente de zero para o ajuste.")
    novo_estoque = _arredondar(produto["stock"] + float(qty_delta))
    if novo_estoque < 0:
        raise ValueError(
            f"O ajuste deixaria o estoque de {produto['name']} negativo:"
            f" atual {produto['stock']:g}, ajuste {float(qty_delta):g}.")
    conn.execute(
        "UPDATE products SET stock = ?, updated_at = ? WHERE id = ?",
        (novo_estoque, agora(), product_id)
    )
    conn.execute(
        "INSERT INTO stock_moves (product_id, type, qty, reason, user_id, created_at)"
        " VALUES (?, 'ajuste', ?, ?, ?, ?)",
        (product_id, float(qty_delta), reason or "Ajuste manual",
         user["id"], agora()),
    )
    log_audit(conn, user["id"], "estoque.ajustar",
              f"Produto {produto['name']}: ajuste de {float(qty_delta):g}."
              f" Estoque {produto['stock']:g} → {novo_estoque:g}. {reason}".strip())
    conn.commit()
    _enfileirar_sync(conn, "estoque", product_id, "criar",
                     sync_mod.payload_estoque({
                         "product_id": product_id, "type": "ajuste",
                         "qty": float(qty_delta),
                         "reason": reason or "Ajuste manual",
                         "created_at": agora()}))
    return _buscar_produto(conn, product_id)


@observability.observado("produto.importar")
def import_products(conn, user: dict, produtos, only_new: bool = False,
                    deactivate_missing: bool = False) -> dict:
    """Importa produtos já normalizados (ver ``zion.import_products``).

    ``produtos``: lista de dicts com as chaves de ``import_products.FIELDS``
    (valores ausentes = None) vindos de ``normalize_rows``.

    Regras:
    - exige ``produto.cadastrar``; se alguma linha atualizar um produto
      existente, exige também ``produto.editar``;
    - cria produto novo; atualiza o existente por código de barras
      (fallback por nome exato, sem diferenciar maiúsculas/minúsculas);
    - linhas repetidas da planilha são deduplicadas (a última vence);
    - com ``only_new=True``, existentes são ignorados, não atualizados;
    - quando o estoque muda, registra stock_moves ('ajuste' na atualização,
      'entrada' na criação) e auditoria;
    - com ``deactivate_missing=True``, desativa os produtos ativos que não
      estão na planilha (migração: tira os de demonstração);
    - uma linha que falhe na gravação é registrada em ``erros`` e não
      aborta o resto (savepoint por linha).

    Retorna o relatório: ``criados``, ``atualizados``, ``ignorados``,
    ``duplicados``, ``desativados`` e ``erros`` (lista de dicts com
    ``linha``, ``produto`` e ``erro``).
    """
    require_permission(user, "produto.cadastrar")
    classificados, resumo = import_products_mod.classify_products(
        conn, produtos, only_new=only_new)
    if any(item["acao"] == "atualizar" for item in classificados):
        require_permission(user, "produto.editar")

    erros = []
    tocados = []
    falhas_criar = 0
    falhas_atualizar = 0
    for item in classificados:
        if item["duplicado"] or item["acao"] == "ignorar":
            continue
        produto = item["produto"]
        conn.execute("SAVEPOINT importacao_linha")
        try:
            if item["acao"] == "criar":
                cursor = conn.execute(
                    "INSERT INTO products (name, barcode, category, unit,"
                    " cost_price, sale_price, stock, min_stock, bulk, active,"
                    " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
                    (produto["name"], produto.get("barcode"),
                     produto.get("category") or "",
                     produto.get("unit") or ("kg" if produto.get("bulk")
                                             else "un"),
                     produto.get("cost_price") or 0,
                     produto.get("sale_price") or 0,
                     produto.get("stock") or 0,
                     produto.get("min_stock") or 0,
                     1 if produto.get("bulk") else 0, agora()),
                )
                produto_id = cursor.lastrowid
                tocados.append(produto_id)
                if produto.get("stock"):
                    conn.execute(
                        "INSERT INTO stock_moves (product_id, type, qty,"
                        " reason, user_id, created_at)"
                        " VALUES (?, 'entrada', ?, ?, ?, ?)",
                        (produto_id, float(produto["stock"]),
                         "Importação Excel", user["id"], agora()),
                    )
            else:
                produto_id = item["existente_id"]
                antes = _buscar_produto(conn, produto_id)
                campos, valores = [], []
                for campo in ("name", "barcode", "category", "unit",
                              "cost_price", "sale_price", "stock",
                              "min_stock", "bulk"):
                    valor = produto.get(campo)
                    if valor is None:
                        continue
                    if campo == "bulk":
                        valor = 1 if valor else 0
                    if campo == "name" and str(valor).lower() == str(
                            antes["name"]).lower():
                        # Só muda a caixa do nome: mantém o nome cadastrado.
                        valor = antes["name"]
                    campos.append(f"{campo} = ?")
                    valores.append(valor)
                campos.append("active = 1")
                campos.append("updated_at = ?")
                valores.append(agora())
                valores.append(produto_id)
                conn.execute(
                    f"UPDATE products SET {', '.join(campos)} WHERE id = ?",
                    valores,
                )
                tocados.append(produto_id)
                estoque_novo = produto.get("stock")
                if (estoque_novo is not None
                        and float(estoque_novo) != float(antes["stock"])):
                    delta = _arredondar(float(estoque_novo)
                                        - float(antes["stock"]))
                    conn.execute(
                        "INSERT INTO stock_moves (product_id, type, qty,"
                        " reason, user_id, created_at)"
                        " VALUES (?, 'ajuste', ?, ?, ?, ?)",
                        (produto_id, delta, "Importação Excel",
                         user["id"], agora()),
                    )
            conn.execute("RELEASE SAVEPOINT importacao_linha")
        except Exception as exc:  # noqa: BLE001 - erro por linha, sem abortar
            conn.execute("ROLLBACK TO SAVEPOINT importacao_linha")
            conn.execute("RELEASE SAVEPOINT importacao_linha")
            if item["acao"] == "criar":
                falhas_criar += 1
            else:
                falhas_atualizar += 1
            erros.append({"linha": produto.get("_linha"),
                          "produto": produto.get("name"),
                          "erro": str(exc)})

    desativados = 0
    if deactivate_missing and tocados:
        marcadores = ",".join("?" for _ in tocados)
        cursor = conn.execute(
            "UPDATE products SET active = 0 WHERE active = 1"
            f" AND id NOT IN ({marcadores})",
            tocados,
        )
        desativados = cursor.rowcount

    log_audit(conn, user["id"], "produto.importar",
              f"Importação de produtos: {resumo['novos'] - falhas_criar}"
              f" criados, {resumo['atualizados'] - falhas_atualizar}"
              f" atualizados, {resumo['ignorados']} ignorados,"
              f" {resumo['duplicados']} duplicados,"
              f" {desativados} desativados,"
              f" {len(erros)} erros.")
    conn.commit()
    for produto_id in tocados:
        produto = _buscar_produto(conn, produto_id)
        if produto is not None:
            _enfileirar_sync(conn, "produto", produto_id, "atualizar",
                             sync_mod.payload_produto(produto))
    return {
        "criados": resumo["novos"] - falhas_criar,
        "atualizados": resumo["atualizados"] - falhas_atualizar,
        "ignorados": resumo["ignorados"],
        "duplicados": resumo["duplicados"],
        "desativados": desativados,
        "erros": erros,
    }


# ---------------------------------------------------------------------------
# Fidelidade e promoções
#
# Fidelidade: o cliente acumula pontos por real gasto na venda (configuração
# em ``config.DEFAULTS["loyalty"]``: pontos a cada X reais) e resgata pontos
# como desconto (Y pontos valem R$ Z). Os pontos ficam em ``loyalty_moves``
# (um movimento por ganho/resgate/estorno) e o saldo é a soma dos movimentos
# — nunca um campo solto, para o extrato sempre fechar com o saldo.
# Promoções: desconto % por produto ou por categoria, com vigência. A
# promoção vigente é aplicada automaticamente no PDV como desconto por item
# e NÃO conta no limite de 10% do desconto manual (é decisão da loja, não
# do operador). Quando produto e categoria têm promoção, vale o maior %.
# ---------------------------------------------------------------------------

def get_loyalty_config(conn) -> dict:
    """Configuração de fidelidade (de ``config``; padrões quando ausente).

    Retorna dict com ``enabled``, ``reais_por_ponto``, ``pontos_por_faixa``,
    ``pontos_para_resgate`` e ``valor_resgate``.
    """
    return {
        "enabled": bool(config_mod.get_setting(
            conn, "loyalty.enabled", True)),
        "reais_por_ponto": float(config_mod.get_setting(
            conn, "loyalty.reais_por_ponto", 10.0)),
        "pontos_por_faixa": int(config_mod.get_setting(
            conn, "loyalty.pontos_por_faixa", 1)),
        "pontos_para_resgate": int(config_mod.get_setting(
            conn, "loyalty.pontos_para_resgate", 100)),
        "valor_resgate": float(config_mod.get_setting(
            conn, "loyalty.valor_resgate", 5.0)),
    }


@observability.observado("config.loyalty")
def set_loyalty_config(conn, user: dict, dados: dict) -> dict:
    """Altera a configuração de fidelidade (exige ``config.alterar``).

    ``dados`` pode trazer qualquer subconjunto das chaves de
    ``get_loyalty_config``. Valores inválidos levantam ValueError em pt-BR.
    """
    require_permission(user, "config.alterar")
    atual = get_loyalty_config(conn)
    novo = dict(atual)
    for chave in ("enabled", "reais_por_ponto", "pontos_por_faixa",
                  "pontos_para_resgate", "valor_resgate"):
        if chave in dados and dados[chave] is not None:
            novo[chave] = dados[chave]
    novo["enabled"] = bool(novo["enabled"])
    if float(novo["reais_por_ponto"]) <= 0:
        raise ValueError(
            "O valor em reais por ponto deve ser maior que zero.")
    if int(novo["pontos_por_faixa"]) < 1:
        raise ValueError("Os pontos por faixa devem ser ao menos 1.")
    if int(novo["pontos_para_resgate"]) < 1:
        raise ValueError("Os pontos para resgate devem ser ao menos 1.")
    if float(novo["valor_resgate"]) < 0:
        raise ValueError("O valor do resgate não pode ser negativo.")
    novo["reais_por_ponto"] = float(novo["reais_por_ponto"])
    novo["pontos_por_faixa"] = int(novo["pontos_por_faixa"])
    novo["pontos_para_resgate"] = int(novo["pontos_para_resgate"])
    novo["valor_resgate"] = _arredondar(novo["valor_resgate"])
    for chave, valor in novo.items():
        config_mod.set_setting(conn, f"loyalty.{chave}", valor)
    log_audit(conn, user["id"], "config.loyalty",
              f"Fidelidade alterada: {novo}.")
    return novo


def saldo_pontos(conn, customer_id: int) -> int:
    """Saldo de pontos de fidelidade de um cliente (soma dos movimentos)."""
    linha = conn.execute(
        "SELECT COALESCE(SUM(points), 0) AS total FROM loyalty_moves"
        " WHERE customer_id = ?", (customer_id,),
    ).fetchone()
    return int(linha["total"])


def extrato_pontos(conn, customer_id: int, limite: int = 50) -> list[dict]:
    """Extrato de pontos de um cliente (movimentos mais recentes primeiro)."""
    linhas = conn.execute(
        "SELECT * FROM loyalty_moves WHERE customer_id = ?"
        " ORDER BY id DESC LIMIT ?", (customer_id, limite),
    ).fetchall()
    return [_linha_para_dict(l) for l in linhas]


def valor_resgate_pontos(conn, customer_id: int,
                         pontos: int) -> tuple[int, float]:
    """Converte pontos em valor de desconto: (pontos_usados, valor em R$).

    Só valem blocos completos de ``pontos_para_resgate`` — o resto fica
    com o cliente. Sem saldo ou sem pontos suficientes para um bloco,
    retorna (0, 0.0). Fidelidade desligada também retorna (0, 0.0).
    """
    cfg = get_loyalty_config(conn)
    if not cfg["enabled"] or int(pontos or 0) <= 0:
        return (0, 0.0)
    saldo = saldo_pontos(conn, customer_id)
    blocos = min(int(pontos), saldo) // cfg["pontos_para_resgate"]
    pontos_usados = blocos * cfg["pontos_para_resgate"]
    return (pontos_usados, _arredondar(blocos * cfg["valor_resgate"]))


def _validar_data_iso(valor, rotulo: str) -> str:
    """Valida uma data 'AAAA-MM-DD' e a devolve (ValueError em pt-BR)."""
    texto = str(valor or "").strip()
    try:
        from datetime import date as _date

        _date.fromisoformat(texto)
    except ValueError:
        raise ValueError(
            f"{rotulo} inválida: use o formato AAAA-MM-DD (ex.: 2026-12-18).")
    return texto


def validar_promocao(dados: dict, conn=None) -> dict:
    """Valida uma promoção e devolve os dados normalizados.

    Regras: nome obrigatório; desconto entre 0% e 100%; início e fim em
    'AAAA-MM-DD' com início <= fim; exatamente um escopo — ``product_id``
    (produto existente) OU ``category`` (texto não vazio).
    """
    dados = dados or {}
    nome = _exigir_texto(dados.get("name"), "nome da promoção")
    try:
        desconto = float(dados.get("discount_pct"))
    except (TypeError, ValueError):
        raise ValueError("Informe o desconto da promoção em %.")
    if desconto <= 0 or desconto > 100:
        raise ValueError("O desconto da promoção deve estar entre 0% e 100%.")
    inicio = _validar_data_iso(dados.get("start_date"), "Data de início")
    fim = _validar_data_iso(dados.get("end_date"), "Data de fim")
    if inicio > fim:
        raise ValueError(
            "A data de início da promoção deve ser anterior ou igual à de fim.")
    produto_id = dados.get("product_id")
    categoria = (dados.get("category") or "").strip() or None
    if produto_id is not None:
        produto_id = int(produto_id)
        if categoria is not None:
            raise ValueError(
                "A promoção vale para um produto OU uma categoria, não os dois.")
        if conn is not None and _buscar_produto(conn, produto_id) is None:
            raise ValueError(f"Produto {produto_id} não encontrado.")
    elif categoria is None:
        raise ValueError(
            "Informe o produto ou a categoria da promoção.")
    return {
        "name": nome,
        "product_id": produto_id,
        "category": categoria,
        "discount_pct": _arredondar(desconto),
        "start_date": inicio,
        "end_date": fim,
        "active": 1 if dados.get("active", True) else 0,
    }


def _promocao_para_dict(linha) -> dict | None:
    return _linha_para_dict(linha)


@observability.observado("promocao.criar")
def create_promotion(conn, user: dict, dados: dict) -> dict:
    """Cria uma promoção (exige ``produto.editar``; valida os dados)."""
    require_permission(user, "produto.editar")
    valido = validar_promocao(dados, conn=conn)
    cursor = conn.execute(
        "INSERT INTO promotions (name, product_id, category, discount_pct,"
        " start_date, end_date, active, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (valido["name"], valido["product_id"], valido["category"],
         valido["discount_pct"], valido["start_date"], valido["end_date"],
         valido["active"], agora()),
    )
    log_audit(conn, user["id"], "promocao.criar",
              f"Promoção '{valido['name']}' criada"
              f" ({valido['discount_pct']:g}%, id {cursor.lastrowid}).")
    conn.commit()
    linha = conn.execute(
        "SELECT * FROM promotions WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _promocao_para_dict(linha)


@observability.observado("promocao.editar")
def update_promotion(conn, user: dict, promotion_id: int, dados: dict) -> dict:
    """Edita uma promoção (exige ``produto.editar``; valida os dados)."""
    require_permission(user, "produto.editar")
    atual = conn.execute(
        "SELECT * FROM promotions WHERE id = ?", (promotion_id,)).fetchone()
    if atual is None:
        raise ValueError(f"Promoção {promotion_id} não encontrada.")
    base = _linha_para_dict(atual)
    base.update(dados or {})
    valido = validar_promocao(base, conn=conn)
    conn.execute(
        "UPDATE promotions SET name=?, product_id=?, category=?,"
        " discount_pct=?, start_date=?, end_date=?, active=? WHERE id=?",
        (valido["name"], valido["product_id"], valido["category"],
         valido["discount_pct"], valido["start_date"], valido["end_date"],
         valido["active"], promotion_id),
    )
    log_audit(conn, user["id"], "promocao.editar",
              f"Promoção '{valido['name']}' (id {promotion_id}) editada.")
    conn.commit()
    linha = conn.execute(
        "SELECT * FROM promotions WHERE id = ?", (promotion_id,)).fetchone()
    return _promocao_para_dict(linha)


@observability.observado("promocao.desativar")
def desativar_promocao(conn, user: dict, promotion_id: int) -> None:
    """Desativa uma promoção (exige ``produto.editar``; não apaga)."""
    require_permission(user, "produto.editar")
    linha = conn.execute(
        "SELECT * FROM promotions WHERE id = ?", (promotion_id,)).fetchone()
    if linha is None:
        raise ValueError(f"Promoção {promotion_id} não encontrada.")
    conn.execute("UPDATE promotions SET active = 0 WHERE id = ?",
                 (promotion_id,))
    log_audit(conn, user["id"], "promocao.desativar",
              f"Promoção '{linha['name']}' (id {promotion_id}) desativada.")
    conn.commit()


def listar_promocoes(conn, somente_ativas: bool = False) -> list[dict]:
    """Lista as promoções (mais recentes primeiro)."""
    sql = "SELECT * FROM promotions"
    if somente_ativas:
        sql += " WHERE active = 1"
    sql += " ORDER BY id DESC"
    return [_linha_para_dict(l) for l in conn.execute(sql).fetchall()]


def promocoes_vigentes(conn, data: str | None = None) -> list[dict]:
    """Promoções ativas cuja vigência cobre ``data`` (padrão: hoje)."""
    data = data or hoje()
    linhas = conn.execute(
        "SELECT * FROM promotions WHERE active = 1"
        " AND start_date <= ? AND end_date >= ? ORDER BY discount_pct DESC",
        (data, data),
    ).fetchall()
    return [_linha_para_dict(l) for l in linhas]


def promocao_para_item(conn, product_id: int, qty: float,
                       unit_price: float, data: str | None = None) -> dict:
    """Desconto de promoção vigente para um item: maior % aplicável.

    Retorna dict com ``valor`` (R$), ``promocao_id``, ``nome`` e ``pct``.
    Sem promoção vigente, ``valor`` é 0.0 e os demais campos são None.
    """
    produto = _buscar_produto(conn, product_id)
    if produto is None:
        return {"valor": 0.0, "promocao_id": None, "nome": None, "pct": 0.0}
    melhor = None
    for promo in promocoes_vigentes(conn, data=data):
        if promo["product_id"] is not None and promo["product_id"] != product_id:
            continue
        if promo["category"] is not None and promo["category"] != produto["category"]:
            continue
        if melhor is None or promo["discount_pct"] > melhor["discount_pct"]:
            melhor = promo
    if melhor is None:
        return {"valor": 0.0, "promocao_id": None, "nome": None, "pct": 0.0}
    valor = _arredondar(float(qty) * float(unit_price)
                        * float(melhor["discount_pct"]) / 100.0)
    return {"valor": valor, "promocao_id": melhor["id"],
            "nome": melhor["name"], "pct": float(melhor["discount_pct"])}


def curva_abc(conn, start: str, end: str) -> list[dict]:
    """Curva ABC de produtos no período (datas 'YYYY-MM-DD', inclusivas).

    Ordena por receita (qty × preço do item) e classifica por receita
    acumulada: A até 80%, B até 95%, C o restante. Cada linha traz
    ``product_name``, ``qty``, ``total``, ``pct_receita``,
    ``pct_acumulado`` e ``classe``. Período sem vendas retorna [].
    """
    linhas = conn.execute(
        "SELECT p.name AS product_name, COALESCE(SUM(si.qty), 0) AS qty,"
        " COALESCE(SUM(si.total), 0) AS total"
        " FROM sale_items si"
        " JOIN sales s ON s.id = si.sale_id"
        " JOIN products p ON p.id = si.product_id"
        " WHERE s.status = 'concluida'"
        " AND substr(s.created_at, 1, 10) BETWEEN ? AND ?"
        " GROUP BY p.id, p.name ORDER BY total DESC, qty DESC",
        (start, end),
    ).fetchall()
    total_geral = _arredondar(sum(float(l["total"]) for l in linhas))
    resultado = []
    acumulado = 0.0
    for linha in linhas:
        total = _arredondar(linha["total"])
        acumulado = _arredondar(acumulado + total)
        pct_acumulado = _arredondar(acumulado / total_geral * 100) if total_geral else 0.0
        classe = "A" if pct_acumulado <= 80 else ("B" if pct_acumulado <= 95 else "C")
        resultado.append({
            "product_name": linha["product_name"],
            "qty": linha["qty"],
            "total": total,
            "pct_receita": _arredondar(total / total_geral * 100) if total_geral else 0.0,
            "pct_acumulado": pct_acumulado,
            "classe": classe,
        })
    return resultado


# ---------------------------------------------------------------------------
# Vendas
# ---------------------------------------------------------------------------

def _validar_e_precificar_itens(conn, user, items):
    """Valida os itens e calcula subtotal/descontos.

    Retorna (linhas, subtotal, desconto_manual, desconto_promo): o desconto
    de promoção é calculado por item (maior % vigente) e NÃO entra no
    desconto manual — por isso não conta no limite de 10% do operador.
    Cada linha traz ``promo_discount``, ``promocao_id`` e ``promocao_nome``.
    """
    if not items:
        raise ValueError("A venda precisa de pelo menos um item.")
    linhas = []
    subtotal = 0.0
    desconto_itens = 0.0
    desconto_promo = 0.0
    for item in items:
        produto = _buscar_produto(conn, item["product_id"])
        if produto is None:
            raise ValueError(f"Produto {item.get('product_id')} não encontrado.")
        if not produto["active"]:
            raise ValueError(f"O produto {produto['name']} está inativo.")
        qty = float(item["qty"])
        if qty <= 0:
            raise ValueError(
                f"Quantidade inválida para o produto {produto['name']}.")
        # Quantidade fracionada só é permitida em produto a granel.
        if qty != int(qty) and not produto["bulk"]:
            raise ValueError(
                f"O produto {produto['name']} não permite quantidade fracionada"
                " (venda somente a granel).")
        unit_price = item.get("unit_price")
        if unit_price is None:
            unit_price = produto["sale_price"]
        else:
            unit_price = float(unit_price)
            if _arredondar(unit_price) != _arredondar(produto["sale_price"]):
                require_permission(user, "preco.alterar")
        if unit_price < 0:
            raise ValueError(
                f"Preço inválido para o produto {produto['name']}.")
        desconto_item = float(item.get("discount") or 0)
        if desconto_item < 0 or desconto_item > _arredondar(qty * unit_price):
            raise ValueError(
                f"Desconto inválido para o produto {produto['name']}.")
        if produto["stock"] - qty < -1e-9:
            raise ValueError(
                f"Estoque insuficiente para o produto {produto['name']}:"
                f" disponível {produto['stock']:g}, solicitado {qty:g}.")
        promo = promocao_para_item(conn, produto["id"], qty, unit_price)
        desconto_promo_item = min(
            promo["valor"], _arredondar(qty * unit_price - desconto_item))
        total_item = _arredondar(
            qty * unit_price - desconto_item - desconto_promo_item)
        subtotal = _arredondar(subtotal + qty * unit_price)
        desconto_itens = _arredondar(desconto_itens + desconto_item)
        desconto_promo = _arredondar(desconto_promo + desconto_promo_item)
        linhas.append({
            "product": produto,
            "qty": qty,
            "unit_price": _arredondar(unit_price),
            "discount": _arredondar(desconto_item),
            "promo_discount": _arredondar(desconto_promo_item),
            "promocao_id": promo["promocao_id"],
            "promocao_nome": promo["nome"],
            "total": total_item,
        })
    return linhas, subtotal, desconto_itens, desconto_promo


def _validar_fiado(conn, payments, customer_id):
    """Valida venda fiada: exige cliente e respeita o limite de crédito."""
    valor_fiado = _arredondar(sum(
        float(p["amount"]) for p in payments if p["method"] == "fiado"
    ))
    if valor_fiado <= 0:
        return
    if customer_id is None:
        raise ValueError("Venda fiada exige um cliente informado.")
    cliente = conn.execute(
        "SELECT * FROM customers WHERE id = ?", (customer_id,)
    ).fetchone()
    if cliente is None:
        raise ValueError(f"Cliente {customer_id} não encontrado.")
    if not cliente["active"]:
        raise ValueError(f"O cliente {cliente['name']} está inativo.")
    em_aberto = conn.execute(
        "SELECT COALESCE(SUM(sp.amount), 0) AS total FROM sale_payments sp"
        " JOIN sales s ON s.id = sp.sale_id"
        " WHERE s.customer_id = ? AND s.status = 'concluida'"
        " AND sp.method = 'fiado'",
        (customer_id,),
    ).fetchone()["total"]
    limite = float(cliente["credit_limit"] or 0)
    if _arredondar(float(em_aberto) + valor_fiado) > limite + 1e-9:
        raise ValueError(
            f"Limite de crédito do cliente {cliente['name']} excedido:"
            f" limite R$ {limite:.2f}, fiado em aberto R$ {float(em_aberto):.2f},"
            f" novo fiado R$ {valor_fiado:.2f}.")


@observability.observado("venda.criar")
def create_sale(conn, user: dict, items, payments, customer_id=None,
                discount: float = 0.0, resgatar_pontos: int = 0) -> dict:
    """Cria uma venda: baixa estoque, registra pagamentos e lançamento financeiro.

    Regras:
    - exige caixa aberto e permissão ``venda.criar``;
    - preço diferente do cadastrado exige ``preco.alterar``;
    - desconto manual acima de 10% do subtotal exige ``desconto.alto``
      (o desconto de promoção vigente e o resgate de pontos NÃO contam
      nesse limite — são decisão da loja / do cliente);
    - estoque insuficiente sempre bloqueia (mensagem com o nome do produto);
    - a soma dos pagamentos deve cobrir o total (troco só com dinheiro);
    - fiado exige cliente e limite de crédito;
    - quantidade fracionada só em produto a granel (``bulk=1``);
    - ``resgatar_pontos``: pontos de fidelidade do cliente a converter em
      desconto (só blocos completos; exige cliente com saldo; o resgate é
      limitado ao total da venda). Venda com cliente acumula pontos
      (1 ponto a cada X reais, conforme a configuração de fidelidade).

    Retorna dict da venda com ``id``, ``total``, ``change`` (troco),
    ``items``, ``payments``, ``promo_discount``, ``loyalty_discount``,
    ``loyalty_points_redeemed`` e ``loyalty_points_earned``.
    """
    require_permission(user, "venda.criar")
    caixa = get_open_cash_register(conn)
    if caixa is None:
        raise ValueError("Nenhum caixa aberto.")

    linhas, subtotal, desconto_itens, desconto_promo = (
        _validar_e_precificar_itens(conn, user, items))
    desconto_total = _arredondar(float(discount or 0) + desconto_itens)
    if desconto_total < 0:
        raise ValueError("O desconto não pode ser negativo.")
    if desconto_total > subtotal + 1e-9:
        raise ValueError("O desconto não pode ser maior que o subtotal da venda.")
    if subtotal > 0 and desconto_total > _arredondar(subtotal * 0.10) + 1e-9:
        require_permission(user, "desconto.alto")

    # Resgate de pontos de fidelidade (exige cliente com saldo).
    desconto_fidelidade = 0.0
    pontos_resgatados = 0
    if int(resgatar_pontos or 0) > 0:
        if customer_id is None:
            raise ValueError(
                "Resgate de pontos exige um cliente informado.")
        pontos_resgatados, desconto_fidelidade = valor_resgate_pontos(
            conn, customer_id, int(resgatar_pontos))
        if desconto_fidelidade <= 0:
            cfg = get_loyalty_config(conn)
            raise ValueError(
                "Pontos insuficientes para resgate: são necessários ao menos"
                f" {cfg['pontos_para_resgate']} pontos"
                f" (saldo atual: {saldo_pontos(conn, customer_id)}).")

    desconto_todos = _arredondar(
        desconto_total + desconto_promo + desconto_fidelidade)
    if desconto_todos > subtotal + 1e-9:
        raise ValueError("O desconto não pode ser maior que o subtotal da venda.")
    total = _arredondar(subtotal - desconto_todos)

    if not payments:
        raise ValueError("A venda precisa de pelo menos um pagamento.")
    soma_pagamentos = 0.0
    for pag in payments:
        if pag["method"] not in METODOS_PAGAMENTO:
            raise ValueError(f"Método de pagamento inválido: {pag['method']}.")
        valor = float(pag["amount"])
        if valor <= 0:
            raise ValueError("O valor do pagamento deve ser maior que zero.")
        soma_pagamentos = _arredondar(soma_pagamentos + valor)
    if soma_pagamentos + 0.01 < total:
        raise ValueError(
            f"Pagamentos insuficientes: total R$ {total:.2f},"
            f" pago R$ {soma_pagamentos:.2f}.")
    troco = _arredondar(soma_pagamentos - total)
    tem_dinheiro = any(p["method"] == "dinheiro" for p in payments)
    if troco > 0.01 and not tem_dinheiro:
        raise ValueError(
            "Troco só é permitido com pagamento em dinheiro: o valor pago"
            " deve ser igual ao total da venda.")

    _validar_fiado(conn, payments, customer_id)

    cursor = conn.execute(
        "INSERT INTO sales (cash_register_id, user_id, customer_id, total,"
        " discount, status, created_at) VALUES (?, ?, ?, ?, ?, 'concluida', ?)",
        (caixa["id"], user["id"], customer_id, total, desconto_todos, agora()),
    )
    sale_id = cursor.lastrowid

    itens_retorno = []
    for linha in linhas:
        produto = linha["product"]
        conn.execute(
            "INSERT INTO sale_items (sale_id, product_id, qty, unit_price, total)"
            " VALUES (?, ?, ?, ?, ?)",
            (sale_id, produto["id"], linha["qty"], linha["unit_price"],
             linha["total"]),
        )
        conn.execute(
            "UPDATE products SET stock = stock - ?, updated_at = ?"
            " WHERE id = ?",
            (linha["qty"], agora(), produto["id"]),
        )
        conn.execute(
            "INSERT INTO stock_moves (product_id, type, qty, reason, user_id,"
            " created_at) VALUES (?, 'venda', ?, ?, ?, ?)",
            (produto["id"], -linha["qty"], f"Venda {sale_id}",
             user["id"], agora()),
        )
        itens_retorno.append({
            "product_id": produto["id"],
            "product_name": produto["name"],
            "qty": linha["qty"],
            "unit_price": linha["unit_price"],
            "promo_discount": linha["promo_discount"],
            "promocao_nome": linha["promocao_nome"],
            "total": linha["total"],
        })

    pagamentos_retorno = []
    for pag in payments:
        conn.execute(
            "INSERT INTO sale_payments (sale_id, method, amount) VALUES (?, ?, ?)",
            (sale_id, pag["method"], _arredondar(float(pag["amount"]))),
        )
        pagamentos_retorno.append({
            "method": pag["method"],
            "amount": _arredondar(float(pag["amount"])),
        })

    # Receita da venda. Fiado fica como valor a receber (paid_date vazio);
    # demais vendas são consideradas recebidas na hora.
    tem_fiado = any(p["method"] == "fiado" for p in payments)
    conn.execute(
        "INSERT INTO finance_entries (type, category, description, amount,"
        " due_date, paid_date, cash_register_id, sale_id, created_at)"
        " VALUES ('receita', 'Vendas', ?, ?, ?, ?, ?, ?, ?)",
        (f"Venda {sale_id}", total, hoje(), None if tem_fiado else hoje(),
         caixa["id"], sale_id, agora()),
    )
    # Fidelidade: resgate (débito) e acúmulo (crédito) de pontos.
    cfg_fidelidade = get_loyalty_config(conn)
    pontos_ganhos = 0
    if customer_id is not None and cfg_fidelidade["enabled"]:
        if pontos_resgatados > 0:
            conn.execute(
                "INSERT INTO loyalty_moves (customer_id, sale_id, points,"
                " reason, created_at) VALUES (?, ?, ?, ?, ?)",
                (customer_id, sale_id, -pontos_resgatados,
                 f"Resgate na venda {sale_id}", agora()),
            )
        if total > 0:
            pontos_ganhos = (
                int(total // cfg_fidelidade["reais_por_ponto"])
                * cfg_fidelidade["pontos_por_faixa"])
            if pontos_ganhos > 0:
                conn.execute(
                    "INSERT INTO loyalty_moves (customer_id, sale_id, points,"
                    " reason, created_at) VALUES (?, ?, ?, ?, ?)",
                    (customer_id, sale_id, pontos_ganhos,
                     f"Venda {sale_id}", agora()),
                )
    log_audit(conn, user["id"], "venda.criar",
              f"Venda {sale_id} criada: total R$ {total:.2f},"
              f" desconto R$ {desconto_todos:.2f} (manual"
              f" R$ {desconto_total:.2f}, promoção"
              f" R$ {desconto_promo:.2f}, fidelidade"
              f" R$ {desconto_fidelidade:.2f}), troco R$ {troco:.2f}.")
    conn.commit()
    _enfileirar_sync(conn, "venda", sale_id, "criar",
                     sync_mod.payload_venda(conn, sale_id))

    return {
        "id": sale_id,
        "cash_register_id": caixa["id"],
        "user_id": user["id"],
        "customer_id": customer_id,
        "total": total,
        "discount": desconto_todos,
        "promo_discount": desconto_promo,
        "loyalty_discount": desconto_fidelidade,
        "loyalty_points_redeemed": pontos_resgatados,
        "loyalty_points_earned": pontos_ganhos,
        "status": "concluida",
        "change": troco,
        "items": itens_retorno,
        "payments": pagamentos_retorno,
    }


@observability.observado("venda.cancelar")
def cancel_sale(conn, user: dict, sale_id: int, reason: str = "") -> None:
    """Cancela uma venda: estorna estoque, lançamento financeiro e pontos.

    Exige permissão ``venda.cancelar``. A venda precisa estar concluída.
    Os pontos de fidelidade da venda são estornados com um movimento inverso.
    """
    require_permission(user, "venda.cancelar")
    venda = conn.execute(
        "SELECT * FROM sales WHERE id = ?", (sale_id,)
    ).fetchone()
    if venda is None:
        raise ValueError(f"Venda {sale_id} não encontrada.")
    if venda["status"] != "concluida":
        raise ValueError("Somente vendas concluídas podem ser canceladas.")

    itens = conn.execute(
        "SELECT * FROM sale_items WHERE sale_id = ?", (sale_id,)
    ).fetchall()
    for item in itens:
        conn.execute(
            "UPDATE products SET stock = stock + ?, updated_at = ?"
            " WHERE id = ?",
            (item["qty"], agora(), item["product_id"]),
        )
        produto = _buscar_produto(conn, item["product_id"])
        conn.execute(
            "INSERT INTO stock_moves (product_id, type, qty, reason, user_id,"
            " created_at) VALUES (?, 'devolucao', ?, ?, ?, ?)",
            (item["product_id"], item["qty"],
             f"Cancelamento da venda {sale_id}", user["id"], agora()),
        )
    # Estorna o lançamento financeiro da venda.
    conn.execute(
        "DELETE FROM finance_entries WHERE sale_id = ?", (sale_id,)
    )
    # Estorna os pontos de fidelidade da venda (ganho menos resgate): um
    # movimento inverso devolve o saldo ao estado anterior à venda.
    if venda["customer_id"] is not None:
        movimento = conn.execute(
            "SELECT COALESCE(SUM(points), 0) AS total FROM loyalty_moves"
            " WHERE sale_id = ?", (sale_id,),
        ).fetchone()["total"]
        if int(movimento) != 0:
            conn.execute(
                "INSERT INTO loyalty_moves (customer_id, sale_id, points,"
                " reason, created_at) VALUES (?, ?, ?, ?, ?)",
                (venda["customer_id"], sale_id, -int(movimento),
                 f"Estorno — cancelamento da venda {sale_id}", agora()),
            )
    conn.execute(
        "UPDATE sales SET status = 'cancelada' WHERE id = ?", (sale_id,)
    )
    log_audit(conn, user["id"], "venda.cancelar",
              f"Venda {sale_id} cancelada. {reason}".strip())
    conn.commit()
    _enfileirar_sync(conn, "venda", sale_id, "atualizar",
                     sync_mod.payload_venda(conn, sale_id))


# ---------------------------------------------------------------------------
# Financeiro
# ---------------------------------------------------------------------------

@observability.observado("financeiro.lancar")
def add_finance_entry(conn, user: dict, type: str, category: str,
                      description: str, amount: float,
                      due_date=None) -> dict:
    """Lança uma receita ou despesa no financeiro.

    Exige permissão ``financeiro.lancar``. O lançamento nasce a pagar/receber
    (``paid_date`` vazio) — a baixa é feita por outro fluxo.
    """
    require_permission(user, "financeiro.lancar")
    if type not in ("receita", "despesa"):
        raise ValueError("Tipo inválido: use 'receita' ou 'despesa'.")
    _exigir_texto(category, "categoria do lançamento")
    _exigir_texto(description, "descrição do lançamento")
    if amount is None or float(amount) <= 0:
        raise ValueError("O valor do lançamento deve ser maior que zero.")
    cursor = conn.execute(
        "INSERT INTO finance_entries (type, category, description, amount,"
        " due_date, paid_date, created_at) VALUES (?, ?, ?, ?, ?, NULL, ?)",
        (type, category, description, _arredondar(amount),
         due_date or hoje(), agora()),
    )
    log_audit(conn, user["id"], "financeiro.lancar",
              f"{type} de R$ {float(amount):.2f} ({category}): {description}.")
    conn.commit()
    linha = conn.execute(
        "SELECT * FROM finance_entries WHERE id = ?", (cursor.lastrowid,)
    ).fetchone()
    return _linha_para_dict(linha)


def dre(conn, start: str, end: str) -> dict:
    """DRE do período (datas 'YYYY-MM-DD', inclusivas).

    receitas: vendas concluídas no período (categoria 'Vendas').
    cmv: custo das vendas no período (qty × cost_price dos itens).
    despesas: lançamentos de despesa no período (exceto movimentações de
    caixa, categoria 'Caixa', que não são despesa do negócio).
    resultado = receitas − cmv − despesas.
    """
    receitas = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS total FROM finance_entries"
        " WHERE type = 'receita' AND category = 'Vendas'"
        " AND substr(created_at, 1, 10) BETWEEN ? AND ?",
        (start, end),
    ).fetchone()["total"]
    cmv = conn.execute(
        "SELECT COALESCE(SUM(si.qty * p.cost_price), 0) AS total"
        " FROM sale_items si"
        " JOIN sales s ON s.id = si.sale_id"
        " JOIN products p ON p.id = si.product_id"
        " WHERE s.status = 'concluida'"
        " AND substr(s.created_at, 1, 10) BETWEEN ? AND ?",
        (start, end),
    ).fetchone()["total"]
    despesas = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS total FROM finance_entries"
        " WHERE type = 'despesa' AND category != 'Caixa'"
        " AND substr(created_at, 1, 10) BETWEEN ? AND ?",
        (start, end),
    ).fetchone()["total"]

    receitas = _arredondar(receitas)
    cmv = _arredondar(cmv)
    despesas = _arredondar(despesas)
    resultado = _arredondar(receitas - cmv - despesas)
    margem = _arredondar(resultado / receitas * 100) if receitas else 0.0
    return {
        "receitas": receitas,
        "cmv": cmv,
        "despesas": despesas,
        "resultado": resultado,
        "margem_pct": margem,
    }


def cash_flow(conn, start: str, end: str) -> dict:
    """Fluxo de caixa do período (datas 'YYYY-MM-DD', inclusivas).

    previsto: receitas − despesas com vencimento (due_date) no período.
    realizado: receitas − despesas com pagamento (paid_date) no período.
    entradas/saidas: lançamentos com due_date no período, em listas de dicts.
    """
    def _soma(tipo, campo):
        linha = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM finance_entries"
            f" WHERE type = ? AND {campo} BETWEEN ? AND ?",
            (tipo, start, end),
        ).fetchone()
        return _arredondar(linha["total"])

    entradas_prev = _soma("receita", "due_date")
    saidas_prev = _soma("despesa", "due_date")
    entradas_real = _soma("receita", "paid_date")
    saidas_real = _soma("despesa", "paid_date")

    entradas = conn.execute(
        "SELECT * FROM finance_entries WHERE type = 'receita'"
        " AND due_date BETWEEN ? AND ? ORDER BY due_date, id",
        (start, end),
    ).fetchall()
    saidas = conn.execute(
        "SELECT * FROM finance_entries WHERE type = 'despesa'"
        " AND due_date BETWEEN ? AND ? ORDER BY due_date, id",
        (start, end),
    ).fetchall()
    return {
        "previsto": _arredondar(entradas_prev - saidas_prev),
        "realizado": _arredondar(entradas_real - saidas_real),
        "entradas": [_linha_para_dict(l) for l in entradas],
        "saidas": [_linha_para_dict(l) for l in saidas],
    }


def sales_report(conn, start: str, end: str) -> dict:
    """Relatório de vendas do período (datas 'YYYY-MM-DD', inclusivas).

    Retorna total_vendas, qtd_vendas, ticket_medio, por_metodo
    (dict método → total) e top_produtos (product_name, qty, total).
    """
    linha = conn.execute(
        "SELECT COALESCE(SUM(total), 0) AS total, COUNT(*) AS qtd FROM sales"
        " WHERE status = 'concluida'"
        " AND substr(created_at, 1, 10) BETWEEN ? AND ?",
        (start, end),
    ).fetchone()
    total_vendas = _arredondar(linha["total"])
    qtd = int(linha["qtd"])
    ticket = _arredondar(total_vendas / qtd) if qtd else 0.0

    metodos = conn.execute(
        "SELECT sp.method AS method, COALESCE(SUM(sp.amount), 0) AS total"
        " FROM sale_payments sp JOIN sales s ON s.id = sp.sale_id"
        " WHERE s.status = 'concluida'"
        " AND substr(s.created_at, 1, 10) BETWEEN ? AND ?"
        " GROUP BY sp.method",
        (start, end),
    ).fetchall()
    por_metodo = {m["method"]: _arredondar(m["total"]) for m in metodos}

    top = conn.execute(
        "SELECT p.name AS product_name, COALESCE(SUM(si.qty), 0) AS qty,"
        " COALESCE(SUM(si.total), 0) AS total"
        " FROM sale_items si"
        " JOIN sales s ON s.id = si.sale_id"
        " JOIN products p ON p.id = si.product_id"
        " WHERE s.status = 'concluida'"
        " AND substr(s.created_at, 1, 10) BETWEEN ? AND ?"
        " GROUP BY p.id, p.name ORDER BY qty DESC, total DESC LIMIT 10",
        (start, end),
    ).fetchall()
    return {
        "total_vendas": total_vendas,
        "qtd_vendas": qtd,
        "ticket_medio": ticket,
        "por_metodo": por_metodo,
        "top_produtos": [
            {
                "product_name": t["product_name"],
                "qty": t["qty"],
                "total": _arredondar(t["total"]),
            }
            for t in top
        ],
    }
