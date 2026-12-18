"""Testes de fidelidade, promoções e curva ABC do Zion System (pytest).

Cobre: configuração de fidelidade, acúmulo e resgate de pontos (inclusive
estorno no cancelamento), promoções por produto/categoria com vigência e
prioridade do maior %, isenção do limite de 10% para promo/resgate, e a
curva ABC. Também verifica o arquivo da capa do login (PNG 495x650).
"""

from __future__ import annotations

import struct
from datetime import date, timedelta
from pathlib import Path

import pytest

from zion.db import get_connection, init_db
from zion.seed import seed_demo_data
from zion.services import (
    authenticate,
    cancel_sale,
    create_promotion,
    create_sale,
    curva_abc,
    desativar_promocao,
    extrato_pontos,
    get_loyalty_config,
    open_cash_register,
    promocao_para_item,
    saldo_pontos,
    set_loyalty_config,
    update_promotion,
    validar_promocao,
    valor_resgate_pontos,
)

HOJE = date.today().isoformat()
ONTEM = (date.today() - timedelta(days=1)).isoformat()
AMANHA = (date.today() + timedelta(days=1)).isoformat()
MES_PASSADO = (date.today() - timedelta(days=40)).isoformat()


@pytest.fixture()
def conn():
    """Banco em memória, inicializado e populado com os dados de demonstração."""
    conexao = get_connection(":memory:")
    init_db(conexao)
    seed_demo_data(conexao)
    yield conexao
    conexao.close()


def usuario(conexao, username, pin):
    user = authenticate(conexao, username, pin)
    assert user is not None, f"não autenticou {username}"
    return user


def abrir_caixa(conexao, user, valor=100.0):
    return open_cash_register(conexao, user, valor)


def produto_por_nome(conexao, nome):
    return dict(conexao.execute(
        "SELECT * FROM products WHERE name = ?", (nome,)).fetchone())


def cliente_por_nome(conexao, nome):
    return dict(conexao.execute(
        "SELECT * FROM customers WHERE name = ?", (nome,)).fetchone())


def vender(conexao, user, nome_produto, qtd=1.0, cliente=None,
           pagamentos=None, **kwargs):
    produto = produto_por_nome(conexao, nome_produto)
    if pagamentos is None:
        pagamentos = [{"method": "dinheiro", "amount": 10000.0}]
    return create_sale(
        conexao, user,
        [{"product_id": produto["id"], "qty": qtd}],
        pagamentos, customer_id=cliente, **kwargs)


# ---------------------------------------------------------------------------
# Capa do login
# ---------------------------------------------------------------------------

def test_capa_login_existe_e_tem_tamanho_certo():
    caminho = Path(__file__).resolve().parent.parent / "zion" / "assets" / "capa_zion.png"
    assert caminho.exists(), "zion/assets/capa_zion.png não encontrado"
    dados = caminho.read_bytes()
    assert dados[:8] == b"\x89PNG\r\n\x1a\n", "a capa não é um PNG válido"
    largura, altura = struct.unpack(">II", dados[16:24])
    assert (largura, altura) == (495, 650)


# ---------------------------------------------------------------------------
# Configuração de fidelidade
# ---------------------------------------------------------------------------

def test_config_fidelidade_padrao(conn):
    cfg = get_loyalty_config(conn)
    assert cfg["enabled"] is True
    assert cfg["reais_por_ponto"] == 10.0
    assert cfg["pontos_por_faixa"] == 1
    assert cfg["pontos_para_resgate"] == 100
    assert cfg["valor_resgate"] == 5.0


def test_config_fidelidade_invalida_falha(conn):
    admin = usuario(conn, "admin", "1234")
    with pytest.raises(ValueError):
        set_loyalty_config(conn, admin, {"reais_por_ponto": 0})
    with pytest.raises(ValueError):
        set_loyalty_config(conn, admin, {"pontos_para_resgate": 0})
    with pytest.raises(ValueError):
        set_loyalty_config(conn, admin, {"valor_resgate": -1})


def test_config_fidelidade_sem_permissao_falha(conn):
    caixa = usuario(conn, "caixa", "3456")
    with pytest.raises(PermissionError):
        set_loyalty_config(conn, caixa, {"reais_por_ponto": 20.0})


def test_config_fidelidade_altera_e_persiste(conn):
    admin = usuario(conn, "admin", "1234")
    novo = set_loyalty_config(conn, admin, {"reais_por_ponto": 20.0,
                                            "valor_resgate": 10.0})
    assert novo["reais_por_ponto"] == 20.0
    assert novo["valor_resgate"] == 10.0
    assert get_loyalty_config(conn)["reais_por_ponto"] == 20.0


# ---------------------------------------------------------------------------
# Acúmulo e resgate de pontos
# ---------------------------------------------------------------------------

def test_venda_com_cliente_acumula_pontos(conn):
    admin = usuario(conn, "admin", "1234")
    abrir_caixa(conn, admin)
    cliente = cliente_por_nome(conn, "Maria da Silva")
    venda = vender(conn, admin, "Ração Cão Adulto Carne 15kg",
                   cliente=cliente["id"])
    # R$ 139,90 / R$ 10,00 = 13 pontos.
    assert venda["loyalty_points_earned"] == 13
    assert saldo_pontos(conn, cliente["id"]) == 13


def test_venda_sem_cliente_nao_acumula_pontos(conn):
    admin = usuario(conn, "admin", "1234")
    abrir_caixa(conn, admin)
    venda = vender(conn, admin, "Ração Cão Adulto Carne 15kg")
    assert venda["loyalty_points_earned"] == 0


def test_fidelidade_desligada_nao_acumula(conn):
    admin = usuario(conn, "admin", "1234")
    set_loyalty_config(conn, admin, {"enabled": False})
    abrir_caixa(conn, admin)
    cliente = cliente_por_nome(conn, "Maria da Silva")
    venda = vender(conn, admin, "Ração Cão Adulto Carne 15kg",
                   cliente=cliente["id"])
    assert venda["loyalty_points_earned"] == 0
    assert saldo_pontos(conn, cliente["id"]) == 0


def test_resgate_de_pontos_como_desconto(conn):
    admin = usuario(conn, "admin", "1234")
    abrir_caixa(conn, admin)
    cliente = cliente_por_nome(conn, "Maria da Silva")
    # 8 vendas de R$ 139,90 = 104 pontos (8 x 13).
    for _ in range(8):
        vender(conn, admin, "Ração Cão Adulto Carne 15kg",
               cliente=cliente["id"])
    assert saldo_pontos(conn, cliente["id"]) == 104
    usados, valor = valor_resgate_pontos(conn, cliente["id"], 104)
    assert (usados, valor) == (100, 5.0)
    venda = vender(conn, admin, "Sachê Cão Carne 100g", qtd=2.0,
                   cliente=cliente["id"], resgatar_pontos=100,
                   pagamentos=[{"method": "dinheiro", "amount": 100.0}])
    assert venda["loyalty_points_redeemed"] == 100
    assert venda["loyalty_discount"] == 5.0
    # Total: 2 x R$ 3,49 = R$ 6,98 - R$ 5,00 = R$ 1,98.
    assert venda["total"] == 1.98
    # Saldo: 104 - 100 resgatados + 0 ganhos (total < R$ 10,00) = 4.
    assert saldo_pontos(conn, cliente["id"]) == 4


def test_resgate_sem_saldo_falha(conn):
    admin = usuario(conn, "admin", "1234")
    abrir_caixa(conn, admin)
    cliente = cliente_por_nome(conn, "Maria da Silva")
    with pytest.raises(ValueError):
        vender(conn, admin, "Sachê Cão Carne 100g", cliente=cliente["id"],
               resgatar_pontos=100)


def test_resgate_abaixo_do_minimo_falha(conn):
    admin = usuario(conn, "admin", "1234")
    abrir_caixa(conn, admin)
    cliente = cliente_por_nome(conn, "Maria da Silva")
    vender(conn, admin, "Ração Cão Adulto Carne 15kg",
           cliente=cliente["id"])
    # 13 pontos: nenhum bloco de 100.
    assert valor_resgate_pontos(conn, cliente["id"], 13) == (0, 0.0)
    with pytest.raises(ValueError):
        vender(conn, admin, "Sachê Cão Carne 100g", cliente=cliente["id"],
               resgatar_pontos=13)


def test_resgate_sem_cliente_falha(conn):
    admin = usuario(conn, "admin", "1234")
    abrir_caixa(conn, admin)
    with pytest.raises(ValueError):
        vender(conn, admin, "Sachê Cão Carne 100g", resgatar_pontos=100)


def test_cancelamento_estorna_pontos(conn):
    admin = usuario(conn, "admin", "1234")
    abrir_caixa(conn, admin)
    cliente = cliente_por_nome(conn, "Maria da Silva")
    venda = vender(conn, admin, "Ração Cão Adulto Carne 15kg",
                   cliente=cliente["id"])
    assert saldo_pontos(conn, cliente["id"]) == 13
    cancel_sale(conn, admin, venda["id"])
    assert saldo_pontos(conn, cliente["id"]) == 0
    movimentos = extrato_pontos(conn, cliente["id"])
    assert any(m["points"] == -13 for m in movimentos)


# ---------------------------------------------------------------------------
# Promoções
# ---------------------------------------------------------------------------

def test_validar_promocao_regras(conn):
    base = {"name": "Promo", "category": "Sachês", "discount_pct": 10,
            "start_date": ONTEM, "end_date": AMANHA}
    assert validar_promocao(base, conn=conn)["discount_pct"] == 10
    with pytest.raises(ValueError):
        validar_promocao({**base, "discount_pct": 0}, conn=conn)
    with pytest.raises(ValueError):
        validar_promocao({**base, "discount_pct": 101}, conn=conn)
    with pytest.raises(ValueError):
        validar_promocao({**base, "start_date": AMANHA,
                          "end_date": ONTEM}, conn=conn)
    with pytest.raises(ValueError):
        validar_promocao({**base, "category": None}, conn=conn)
    with pytest.raises(ValueError):
        validar_promocao({**base, "product_id": 1}, conn=conn)
    with pytest.raises(ValueError):
        validar_promocao({**base, "product_id": 99999}, conn=conn)


def test_promocao_por_produto_aplicada_na_venda(conn):
    admin = usuario(conn, "admin", "1234")
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    create_promotion(conn, admin, {
        "name": "Sachê em oferta", "product_id": produto["id"],
        "discount_pct": 20, "start_date": ONTEM, "end_date": AMANHA})
    abrir_caixa(conn, admin)
    venda = vender(conn, admin, "Sachê Cão Carne 100g", qtd=10.0)
    # 10 x R$ 3,49 = R$ 34,90 - 20% = R$ 27,92.
    assert venda["promo_discount"] == 6.98
    assert venda["total"] == 27.92
    assert venda["items"][0]["promocao_nome"] == "Sachê em oferta"


def test_promocao_fora_da_vigencia_nao_aplica(conn):
    admin = usuario(conn, "admin", "1234")
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    create_promotion(conn, admin, {
        "name": "Promo futura", "product_id": produto["id"],
        "discount_pct": 50, "start_date": AMANHA, "end_date": AMANHA})
    create_promotion(conn, admin, {
        "name": "Promo passada", "product_id": produto["id"],
        "discount_pct": 50, "start_date": MES_PASSADO, "end_date": ONTEM})
    assert promocao_para_item(conn, produto["id"], 1.0, 3.49)["valor"] == 0.0


def test_promocao_por_categoria_e_maior_percentual_vence(conn):
    admin = usuario(conn, "admin", "1234")
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    create_promotion(conn, admin, {
        "name": "Sachês 10%", "category": "Sachês",
        "discount_pct": 10, "start_date": ONTEM, "end_date": AMANHA})
    create_promotion(conn, admin, {
        "name": "Sachê cão 25%", "product_id": produto["id"],
        "discount_pct": 25, "start_date": ONTEM, "end_date": AMANHA})
    promo = promocao_para_item(conn, produto["id"], 2.0, 3.49)
    assert promo["pct"] == 25
    assert promo["valor"] == 1.75  # 2 x 3,49 x 25% = 1,745 -> 1,75
    assert promo["nome"] == "Sachê cão 25%"


def test_promocao_nao_exige_desconto_alto(conn):
    # Caixa não tem 'desconto.alto', mas a promoção de 20% é da loja:
    # a venda deve passar sem essa permissão.
    admin = usuario(conn, "admin", "1234")
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    create_promotion(conn, admin, {
        "name": "Sachê 20%", "product_id": produto["id"],
        "discount_pct": 20, "start_date": ONTEM, "end_date": AMANHA})
    caixa = usuario(conn, "caixa", "3456")
    abrir_caixa(conn, caixa)
    venda = vender(conn, caixa, "Sachê Cão Carne 100g", qtd=10.0)
    assert venda["total"] == 27.92


def test_desativar_promocao_para_de_aplicar(conn):
    admin = usuario(conn, "admin", "1234")
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    promo = create_promotion(conn, admin, {
        "name": "Sachê 20%", "product_id": produto["id"],
        "discount_pct": 20, "start_date": ONTEM, "end_date": AMANHA})
    desativar_promocao(conn, admin, promo["id"])
    assert promocao_para_item(conn, produto["id"], 1.0, 3.49)["valor"] == 0.0


def test_editar_promocao(conn):
    admin = usuario(conn, "admin", "1234")
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    promo = create_promotion(conn, admin, {
        "name": "Sachê 10%", "product_id": produto["id"],
        "discount_pct": 10, "start_date": ONTEM, "end_date": AMANHA})
    atualizado = update_promotion(conn, admin, promo["id"],
                                  {"discount_pct": 30})
    assert atualizado["discount_pct"] == 30


# ---------------------------------------------------------------------------
# Curva ABC
# ---------------------------------------------------------------------------

def test_curva_abc_classifica_por_receita(conn):
    admin = usuario(conn, "admin", "1234")
    abrir_caixa(conn, admin)
    # Receitas: ração R$ 139,90; sachê gato 20 x R$ 3,29 = R$ 65,80;
    # sachê cão 10 x R$ 3,49 = R$ 34,90; petisco R$ 12,90.
    # Total R$ 253,50. Acumulado: 55,2% (A), 81,1% (B), 94,9% (B), 100% (C).
    vender(conn, admin, "Ração Cão Adulto Carne 15kg")
    vender(conn, admin, "Sachê Gato Frango 85g", qtd=20.0)
    vender(conn, admin, "Sachê Cão Carne 100g", qtd=10.0)
    vender(conn, admin, "Petisco Biscoito Ossinho 500g")
    abc = curva_abc(conn, HOJE, HOJE)
    assert [a["product_name"] for a in abc] == [
        "Ração Cão Adulto Carne 15kg",
        "Sachê Gato Frango 85g",
        "Sachê Cão Carne 100g",
        "Petisco Biscoito Ossinho 500g"]
    assert abc[0]["classe"] == "A"
    assert abc[0]["pct_acumulado"] == pytest.approx(55.2, abs=0.1)
    assert abc[1]["classe"] == "B"
    assert abc[2]["classe"] == "B"
    assert abc[3]["classe"] == "C"
    assert abc[-1]["pct_acumulado"] == 100.0


def test_curva_abc_sem_vendas_retorna_vazia(conn):
    assert curva_abc(conn, HOJE, HOJE) == []
