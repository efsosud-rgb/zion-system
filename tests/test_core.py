"""Testes do núcleo do Zion System (pytest, sem Tkinter, sem rede).

Cobre: autenticação, permissões por papel, caixa, vendas (simples, a granel,
multi-pagamento, desconto, preço, fiado, estoque), cancelamento, DRE,
fluxo de caixa, estoque mínimo e ajuste de estoque.
"""

from __future__ import annotations

from datetime import date

import pytest

from zion.db import get_connection, hash_pin, init_db, verify_pin
from zion.seed import seed_demo_data
from zion.services import (
    add_finance_entry,
    adjust_stock,
    authenticate,
    cancel_sale,
    cash_flow,
    close_cash_register,
    create_sale,
    dre,
    get_low_stock,
    get_open_cash_register,
    has_permission,
    open_cash_register,
    register_cash_move,
    require_permission,
    sales_report,
    search_products,
)

HOJE = date.today().isoformat()


# ---------------------------------------------------------------------------
# Fixtures e helpers
# ---------------------------------------------------------------------------

@pytest.fixture()
def conn():
    """Banco em memória, inicializado e populado com os dados de demonstração."""
    conexao = get_connection(":memory:")
    init_db(conexao)
    seed_demo_data(conexao)
    yield conexao
    conexao.close()


def usuario(conexao, username, pin):
    """Autentica e retorna o dict do usuário (falha se não autenticar)."""
    user = authenticate(conexao, username, pin)
    assert user is not None, f"não autenticou {username}"
    return user


def abrir_caixa(conexao, user, valor=100.0):
    return open_cash_register(conexao, user, valor)


def produto_por_nome(conexao, nome):
    linha = conexao.execute(
        "SELECT * FROM products WHERE name = ?", (nome,)
    ).fetchone()
    return dict(linha)


def criar_produto(conexao, nome, preco_venda, preco_custo=0.0, estoque=100.0,
                  minimo=0.0, bulk=0, unidade="un", barcode=None):
    cursor = conexao.execute(
        "INSERT INTO products (name, barcode, category, unit, cost_price,"
        " sale_price, stock, min_stock, bulk, active, created_at)"
        " VALUES (?, ?, 'Teste', ?, ?, ?, ?, ?, ?, 1, '2026-12-18 00:00:00')",
        (nome, barcode, unidade, preco_custo, preco_venda, estoque,
         minimo, bulk),
    )
    conexao.commit()
    return dict(conexao.execute(
        "SELECT * FROM products WHERE id = ?", (cursor.lastrowid,)).fetchone())


def cliente_por_nome(conexao, nome):
    linha = conexao.execute(
        "SELECT * FROM customers WHERE name = ?", (nome,)
    ).fetchone()
    return dict(linha)


# ---------------------------------------------------------------------------
# Autenticação e PIN
# ---------------------------------------------------------------------------

def test_hash_e_verify_pin():
    h = hash_pin("1234")
    assert h != "1234"
    assert verify_pin("1234", h) is True
    assert verify_pin("9999", h) is False
    assert verify_pin("1234", "formato-invalido") is False
    # Dois hashes do mesmo PIN são diferentes (salt aleatório).
    assert hash_pin("1234") != h


def test_autenticacao_ok(conn):
    user = authenticate(conn, "admin", "1234")
    assert user is not None
    assert user["username"] == "admin"
    assert user["role"] == "administrador"
    assert user["name"] == "Administrador"


def test_autenticacao_pin_errado_e_usuario_inexistente(conn):
    assert authenticate(conn, "admin", "0000") is None
    assert authenticate(conn, "ninguem", "1234") is None


def test_autenticacao_usuario_inativo(conn):
    conn.execute("UPDATE users SET active = 0 WHERE username = 'caixa'")
    conn.commit()
    assert authenticate(conn, "caixa", "3456") is None


# ---------------------------------------------------------------------------
# Permissões
# ---------------------------------------------------------------------------

def test_permissoes_por_papel():
    admin = {"role": "administrador"}
    gerente = {"role": "gerente"}
    caixa = {"role": "caixa"}
    estoque = {"role": "estoque"}
    assert has_permission(admin, "usuario.gerenciar") is True
    assert has_permission(gerente, "usuario.gerenciar") is False
    assert has_permission(gerente, "venda.cancelar") is True
    assert has_permission(gerente, "desconto.alto") is True
    assert has_permission(caixa, "venda.criar") is True
    assert has_permission(caixa, "caixa.abrir") is True
    assert has_permission(caixa, "estoque.ajustar") is False
    assert has_permission(caixa, "desconto.alto") is False
    assert has_permission(estoque, "estoque.ajustar") is True
    assert has_permission(estoque, "produto.cadastrar") is True
    assert has_permission(estoque, "venda.criar") is False
    assert has_permission({"role": "papel-inexistente"}, "venda.criar") is False
    assert has_permission({}, "venda.criar") is False


def test_has_permission_com_lista_explicita():
    user = {"role": "caixa", "permissions": ["venda.cancelar"]}
    assert has_permission(user, "venda.cancelar") is True
    assert has_permission(user, "venda.criar") is False


def test_require_permission_levanta_erro():
    with pytest.raises(PermissionError):
        require_permission({"role": "caixa"}, "estoque.ajustar")


# ---------------------------------------------------------------------------
# Caixa
# ---------------------------------------------------------------------------

def test_abertura_e_fechamento_de_caixa_com_diferenca(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    admin = usuario(conn, "admin", "1234")
    caixa = abrir_caixa(conn, caixa_user, 100.0)
    assert caixa["status"] == "aberto"
    assert caixa["opening_amount"] == 100.0
    assert get_open_cash_register(conn)["id"] == caixa["id"]

    produto = criar_produto(conn, "Produto Caixa", 50.0, preco_custo=20.0)
    create_sale(conn, caixa_user,
                [{"product_id": produto["id"], "qty": 1}],
                [{"method": "dinheiro", "amount": 50.0}])
    # Sangria de R$ 10 e suprimento de R$ 5.
    register_cash_move(conn, admin, caixa["id"], "sangria", 10.0, "Banco")
    register_cash_move(conn, admin, caixa["id"], "suprimento", 5.0, "Troco")

    fechado = close_cash_register(conn, caixa_user, caixa["id"], 143.0)
    assert fechado["status"] == "fechado"
    # Esperado: 100 + 50 (dinheiro) − 10 (sangria) + 5 (suprimento) = 145.
    assert fechado["expected_amount"] == 145.0
    assert fechado["counted_amount"] == 143.0
    assert fechado["difference"] == -2.0
    assert get_open_cash_register(conn) is None


def test_abrir_segundo_caixa_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 100.0)
    with pytest.raises(ValueError, match="existe um caixa aberto"):
        abrir_caixa(conn, caixa_user, 50.0)


def test_fechar_caixa_ja_fechado_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    caixa = abrir_caixa(conn, caixa_user, 0.0)
    close_cash_register(conn, caixa_user, caixa["id"], 0.0)
    with pytest.raises(ValueError, match="já está fechado"):
        close_cash_register(conn, caixa_user, caixa["id"], 0.0)


def test_sangria_sem_permissao_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    caixa = abrir_caixa(conn, caixa_user, 100.0)
    with pytest.raises(PermissionError):
        register_cash_move(conn, caixa_user, caixa["id"], "sangria", 10.0)


def test_abrir_caixa_sem_permissao_falha(conn):
    estoquista = usuario(conn, "estoquista", "4567")
    with pytest.raises(PermissionError):
        open_cash_register(conn, estoquista, 100.0)


# ---------------------------------------------------------------------------
# Vendas
# ---------------------------------------------------------------------------

def test_venda_simples_baixa_estoque_total_e_troco(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 100.0)
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    estoque_antes = produto["stock"]

    venda = create_sale(
        conn, caixa_user,
        [{"product_id": produto["id"], "qty": 2}],
        [{"method": "dinheiro", "amount": 10.0}],
    )
    assert venda["total"] == pytest.approx(2 * 3.49)
    assert venda["change"] == pytest.approx(10.0 - 2 * 3.49)
    assert venda["status"] == "concluida"
    assert len(venda["items"]) == 1
    assert venda["items"][0]["qty"] == 2

    depois = produto_por_nome(conn, "Sachê Cão Carne 100g")
    assert depois["stock"] == estoque_antes - 2

    # Movimento de estoque e lançamento financeiro da venda existem.
    move = conn.execute(
        "SELECT * FROM stock_moves WHERE product_id = ? AND type = 'venda'",
        (produto["id"],)).fetchone()
    assert move is not None and move["qty"] == -2
    lanc = conn.execute(
        "SELECT * FROM finance_entries WHERE sale_id = ?",
        (venda["id"],)).fetchone()
    assert lanc is not None and lanc["category"] == "Vendas"


def test_venda_a_granel_fracionada(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 50.0)
    produto = produto_por_nome(conn, "Ração Cão Adulto Granel")
    estoque_antes = produto["stock"]

    venda = create_sale(
        conn, caixa_user,
        [{"product_id": produto["id"], "qty": 2.5}],
        [{"method": "pix", "amount": 29.75}],
    )
    assert venda["total"] == pytest.approx(2.5 * 11.90)
    assert venda["change"] == 0.0
    depois = produto_por_nome(conn, "Ração Cão Adulto Granel")
    assert depois["stock"] == pytest.approx(estoque_antes - 2.5)


def test_quantidade_fracionada_em_produto_nao_granel_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 50.0)
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    with pytest.raises(ValueError, match="fracionada"):
        create_sale(conn, caixa_user,
                    [{"product_id": produto["id"], "qty": 1.5}],
                    [{"method": "dinheiro", "amount": 10.0}])


def test_venda_multi_pagamento(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    produto = criar_produto(conn, "Produto Multi", 100.0, preco_custo=40.0)
    venda = create_sale(
        conn, caixa_user,
        [{"product_id": produto["id"], "qty": 1}],
        [{"method": "dinheiro", "amount": 40.0},
         {"method": "pix", "amount": 35.0},
         {"method": "credito", "amount": 25.0}],
    )
    assert venda["total"] == 100.0
    assert venda["change"] == 0.0
    assert len(venda["payments"]) == 3


def test_troco_sem_dinheiro_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    produto = criar_produto(conn, "Produto Troco", 50.0)
    with pytest.raises(ValueError, match="Troco"):
        create_sale(conn, caixa_user,
                    [{"product_id": produto["id"], "qty": 1}],
                    [{"method": "pix", "amount": 60.0}])


def test_desconto_alto_sem_permissao_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    produto = criar_produto(conn, "Produto Desconto", 100.0)
    # 15% de desconto, acima dos 10% permitidos sem 'desconto.alto'.
    with pytest.raises(PermissionError):
        create_sale(conn, caixa_user,
                    [{"product_id": produto["id"], "qty": 1}],
                    [{"method": "dinheiro", "amount": 85.0}],
                    discount=15.0)


def test_desconto_alto_com_permissao_ok(conn):
    gerente = usuario(conn, "gerente", "2345")
    abrir_caixa(conn, gerente, 0.0)
    produto = criar_produto(conn, "Produto Desconto 2", 100.0)
    venda = create_sale(conn, gerente,
                        [{"product_id": produto["id"], "qty": 1}],
                        [{"method": "dinheiro", "amount": 85.0}],
                        discount=15.0)
    assert venda["total"] == 85.0
    assert venda["discount"] == 15.0


def test_desconto_de_10_porcento_sem_permissao_ok(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    produto = criar_produto(conn, "Produto Desconto 3", 100.0)
    venda = create_sale(conn, caixa_user,
                        [{"product_id": produto["id"], "qty": 1}],
                        [{"method": "dinheiro", "amount": 90.0}],
                        discount=10.0)
    assert venda["total"] == 90.0


def test_alteracao_de_preco_sem_permissao_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    with pytest.raises(PermissionError):
        create_sale(conn, caixa_user,
                    [{"product_id": produto["id"], "qty": 1,
                      "unit_price": 2.99}],
                    [{"method": "dinheiro", "amount": 2.99}])


def test_alteracao_de_preco_com_permissao_ok(conn):
    gerente = usuario(conn, "gerente", "2345")
    abrir_caixa(conn, gerente, 0.0)
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    venda = create_sale(conn, gerente,
                        [{"product_id": produto["id"], "qty": 2,
                          "unit_price": 2.99}],
                        [{"method": "dinheiro", "amount": 5.98}])
    assert venda["total"] == pytest.approx(5.98)


def test_venda_sem_caixa_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    with pytest.raises(ValueError, match="Nenhum caixa aberto"):
        create_sale(conn, caixa_user,
                    [{"product_id": produto["id"], "qty": 1}],
                    [{"method": "dinheiro", "amount": 3.49}])


def test_venda_estoque_insuficiente_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    with pytest.raises(ValueError, match="Estoque insuficiente.*Sachê Cão Carne 100g"):
        create_sale(conn, caixa_user,
                    [{"product_id": produto["id"], "qty": 9999}],
                    [{"method": "dinheiro", "amount": 99999.0}])


def test_fiado_sem_cliente_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    produto = criar_produto(conn, "Produto Fiado", 100.0)
    with pytest.raises(ValueError, match="fiada exige um cliente"):
        create_sale(conn, caixa_user,
                    [{"product_id": produto["id"], "qty": 1}],
                    [{"method": "fiado", "amount": 100.0}])


def test_fiado_acima_do_limite_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    cliente = cliente_por_nome(conn, "Maria da Silva")  # limite R$ 500,00
    granel = produto_por_nome(conn, "Ração Cão Adulto Granel")
    # 51 kg × R$ 11,90 = R$ 606,90 > limite de R$ 500,00.
    with pytest.raises(ValueError, match="Limite de crédito"):
        create_sale(conn, caixa_user,
                    [{"product_id": granel["id"], "qty": 51}],
                    [{"method": "fiado", "amount": 606.90}],
                    customer_id=cliente["id"])


def test_fiado_dentro_do_limite_ok(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    cliente = cliente_por_nome(conn, "Maria da Silva")
    produto = criar_produto(conn, "Produto Fiado 2", 100.0)
    venda = create_sale(conn, caixa_user,
                        [{"product_id": produto["id"], "qty": 2}],
                        [{"method": "fiado", "amount": 200.0}],
                        customer_id=cliente["id"])
    assert venda["total"] == 200.0
    # Segunda venda fiada que estoura o limite acumulado falha.
    with pytest.raises(ValueError, match="Limite de crédito"):
        create_sale(conn, caixa_user,
                    [{"product_id": produto["id"], "qty": 4}],
                    [{"method": "fiado", "amount": 400.0}],
                    customer_id=cliente["id"])


def test_cancelamento_estorna_estoque(conn):
    gerente = usuario(conn, "gerente", "2345")
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    estoque_antes = produto["stock"]
    venda = create_sale(conn, caixa_user,
                        [{"product_id": produto["id"], "qty": 3}],
                        [{"method": "dinheiro", "amount": 10.47}])
    assert produto_por_nome(conn, "Sachê Cão Carne 100g")["stock"] == estoque_antes - 3

    cancel_sale(conn, gerente, venda["id"], "Cliente desistiu")
    assert produto_por_nome(conn, "Sachê Cão Carne 100g")["stock"] == estoque_antes
    status = conn.execute(
        "SELECT status FROM sales WHERE id = ?", (venda["id"],)).fetchone()["status"]
    assert status == "cancelada"
    # Lançamento financeiro da venda foi estornado.
    assert conn.execute(
        "SELECT COUNT(*) AS n FROM finance_entries WHERE sale_id = ?",
        (venda["id"],)).fetchone()["n"] == 0


def test_cancelamento_sem_permissao_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    venda = create_sale(conn, caixa_user,
                        [{"product_id": produto["id"], "qty": 1}],
                        [{"method": "dinheiro", "amount": 3.49}])
    with pytest.raises(PermissionError):
        cancel_sale(conn, caixa_user, venda["id"])


# ---------------------------------------------------------------------------
# Relatórios
# ---------------------------------------------------------------------------

def test_dre_com_numeros_conhecidos(conn):
    admin = usuario(conn, "admin", "1234")
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    prod_a = criar_produto(conn, "Prod A", 20.0, preco_custo=10.0)
    prod_b = criar_produto(conn, "Prod B", 15.0, preco_custo=5.0)
    create_sale(conn, caixa_user,
                [{"product_id": prod_a["id"], "qty": 2},
                 {"product_id": prod_b["id"], "qty": 1}],
                [{"method": "dinheiro", "amount": 55.0}])
    add_finance_entry(conn, admin, "despesa", "Aluguel",
                      "Aluguel da loja", 5.0, due_date=HOJE)

    resultado = dre(conn, HOJE, HOJE)
    assert resultado["receitas"] == 55.0
    assert resultado["cmv"] == 25.0  # 2×10 + 1×5
    assert resultado["despesas"] == 5.0
    assert resultado["resultado"] == 25.0  # 55 − 25 − 5
    assert resultado["margem_pct"] == 45.45  # 25/55, arredondado a 2 casas


def test_dre_sem_vendas_zerado(conn):
    resultado = dre(conn, HOJE, HOJE)
    assert resultado == {"receitas": 0.0, "cmv": 0.0, "despesas": 0.0,
                         "resultado": 0.0, "margem_pct": 0.0}


def test_fluxo_de_caixa(conn):
    admin = usuario(conn, "admin", "1234")
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    produto = criar_produto(conn, "Produto Fluxo", 10.0, preco_custo=4.0)
    create_sale(conn, caixa_user,
                [{"product_id": produto["id"], "qty": 1}],
                [{"method": "dinheiro", "amount": 10.0}])
    add_finance_entry(conn, admin, "receita", "Outras",
                      "Receita manual", 100.0, due_date=HOJE)
    add_finance_entry(conn, admin, "despesa", "Fornecedor",
                      "Conta a pagar", 40.0, due_date=HOJE)

    fluxo = cash_flow(conn, HOJE, HOJE)
    # Previsto: (10 venda + 100 manual) − 40 = 70. Realizado: só a venda
    # em dinheiro foi paga (lançamentos manuais nascem a pagar/receber).
    assert fluxo["previsto"] == 70.0
    assert fluxo["realizado"] == 10.0
    assert len(fluxo["entradas"]) == 2
    assert len(fluxo["saidas"]) == 1
    assert sum(e["amount"] for e in fluxo["entradas"]) == 110.0


def test_relatorio_de_vendas(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa_user, 0.0)
    prod_a = criar_produto(conn, "Prod Rel A", 20.0, preco_custo=10.0)
    prod_b = criar_produto(conn, "Prod Rel B", 30.0, preco_custo=10.0)
    create_sale(conn, caixa_user,
                [{"product_id": prod_a["id"], "qty": 2}],
                [{"method": "dinheiro", "amount": 40.0}])
    create_sale(conn, caixa_user,
                [{"product_id": prod_b["id"], "qty": 1}],
                [{"method": "pix", "amount": 30.0}])

    rel = sales_report(conn, HOJE, HOJE)
    assert rel["total_vendas"] == 70.0
    assert rel["qtd_vendas"] == 2
    assert rel["ticket_medio"] == 35.0
    assert rel["por_metodo"] == {"dinheiro": 40.0, "pix": 30.0}
    assert rel["top_produtos"][0]["product_name"] == "Prod Rel A"
    assert rel["top_produtos"][0]["qty"] == 2


# ---------------------------------------------------------------------------
# Estoque
# ---------------------------------------------------------------------------

def test_estoque_minimo(conn):
    criar_produto(conn, "Produto Escasso", 10.0, estoque=2.0, minimo=5.0)
    criar_produto(conn, "Produto Ok", 10.0, estoque=50.0, minimo=5.0)
    baixos = get_low_stock(conn)
    nomes = [p["name"] for p in baixos]
    assert "Produto Escasso" in nomes
    assert "Produto Ok" not in nomes
    # Produto com estoque igual ao mínimo também entra na lista.
    criar_produto(conn, "Produto No Limite", 10.0, estoque=5.0, minimo=5.0)
    nomes = [p["name"] for p in get_low_stock(conn)]
    assert "Produto No Limite" in nomes


def test_ajuste_de_estoque_sem_permissao_falha(conn):
    caixa_user = usuario(conn, "caixa", "3456")
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    with pytest.raises(PermissionError):
        adjust_stock(conn, caixa_user, produto["id"], 10, "Teste")


def test_ajuste_de_estoque_com_permissao_ok(conn):
    estoquista = usuario(conn, "estoquista", "4567")
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    estoque_antes = produto["stock"]
    atualizado = adjust_stock(conn, estoquista, produto["id"], -5, "Quebra")
    assert atualizado["stock"] == estoque_antes - 5
    move = conn.execute(
        "SELECT * FROM stock_moves WHERE product_id = ? AND type = 'ajuste'",
        (produto["id"],)).fetchone()
    assert move is not None and move["qty"] == -5


def test_busca_de_produtos(conn):
    assert any(p["name"] == "Sachê Cão Carne 100g"
               for p in search_products(conn, "Sachê"))
    assert len(search_products(conn, "7891000000059")) == 1
    assert search_products(conn, "produto que não existe") == []
    assert len(search_products(conn, "")) >= 15


# ---------------------------------------------------------------------------
# Seed
# ---------------------------------------------------------------------------

def test_seed_idempotente_e_completo(conn):
    assert conn.execute(
        "SELECT value FROM settings WHERE key = 'company.name'"
    ).fetchone()["value"] == "Garcia Rações"
    assert conn.execute(
        "SELECT value FROM settings WHERE key = 'seed.demo'"
    ).fetchone()["value"] == "1"
    assert conn.execute("SELECT COUNT(*) AS n FROM products").fetchone()["n"] == 15
    assert conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] == 4
    assert conn.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"] == 3
    assert conn.execute("SELECT COUNT(*) AS n FROM suppliers").fetchone()["n"] == 2
    granel = conn.execute(
        "SELECT COUNT(*) AS n FROM products WHERE bulk = 1 AND unit = 'kg'"
    ).fetchone()["n"]
    assert granel >= 5
    assert get_open_cash_register(conn) is None  # seed não abre caixa
    # Segunda chamada não duplica nada.
    resultado = seed_demo_data(conn)
    assert resultado["seeded"] is False
    assert conn.execute("SELECT COUNT(*) AS n FROM products").fetchone()["n"] == 15
    assert conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] == 4
