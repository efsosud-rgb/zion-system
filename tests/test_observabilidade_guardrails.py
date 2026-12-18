"""Testes de observabilidade e guardrails de dados (pytest, sem Tkinter).

Cobre: log estruturado em memória e em arquivo, medição de operações
(ok/erro), métricas locais (vendas/dia, tempo do PDV, erros), validação
centralizada de produtos/clientes/fornecedores/usuários/NFC-e e os CRUDs
de cadastro em services.py.
"""

from __future__ import annotations

import json

import pytest

from zion import observability
from zion.db import get_connection, init_db
from zion.seed import seed_demo_data
from zion.services import (
    add_finance_entry,
    adjust_stock,
    authenticate,
    create_customer,
    create_product,
    create_supplier,
    create_user,
    create_sale,
    open_cash_register,
    update_customer,
    update_product,
    update_user,
    validar_cnpj,
    validar_cpf,
    validar_cpf_cnpj,
    validar_email,
    validar_emitente_nfce,
    validar_nfce_emissao,
    validar_pin,
    validar_produto,
)

CPF_VALIDO = "529.982.247-25"
CPF_DV_ERRADO = "529.982.247-26"
CNPJ_VALIDO = "11.222.333/0001-81"
CNPJ_DV_ERRADO = "11.222.333/0001-82"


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


@pytest.fixture()
def logs(tmp_path):
    """Observabilidade com log em arquivo temporário (limpo ao final)."""
    observability.reset()
    pasta = tmp_path / "logs"
    observability.configure(log_dir=pasta)
    yield pasta
    observability.reset()


def usuario(conexao, username, pin):
    user = authenticate(conexao, username, pin)
    assert user is not None, f"não autenticou {username}"
    return user


def produto_valido(**extras):
    dados = {
        "name": "Ração Teste",
        "barcode": "7890000000001",
        "category": "Rações",
        "unit": "kg",
        "cost_price": 10.0,
        "sale_price": 15.0,
        "stock": 20.0,
        "min_stock": 5.0,
        "bulk": True,
        "active": True,
    }
    dados.update(extras)
    return dados


def venda_granel(conexao, admin):
    caixa = usuario(conexao, "caixa", "3456")
    open_cash_register(conexao, caixa, 100.0)
    produto = produto_por_nome(conexao, "Ração Cão Adulto Granel")
    return create_sale(
        conexao, caixa,
        [{"product_id": produto["id"], "qty": 2.5}],
        [{"method": "pix", "amount": 29.75}])


def produto_por_nome(conexao, nome):
    linha = conexao.execute(
        "SELECT * FROM products WHERE name = ?", (nome,)).fetchone()
    return dict(linha)


# ---------------------------------------------------------------------------
# Observabilidade — registro e leitura
# ---------------------------------------------------------------------------

def test_registrar_operacao_em_memoria(logs):
    observability.registrar_operacao(
        "venda.criar", usuario={"name": "Caixa"}, duracao_ms=12.5,
        detalhe="Venda 1")
    eventos = observability.ler_eventos()
    assert len(eventos) == 1
    evento = eventos[0]
    assert evento["operacao"] == "venda.criar"
    assert evento["usuario"] == "Caixa"
    assert evento["duracao_ms"] == 12.5
    assert evento["status"] == "ok"
    assert evento["erro"] == ""


def test_registrar_erro_e_ultimos_erros(logs):
    observability.registrar_operacao("caixa.abrir", status="ok")
    observability.registrar_operacao(
        "venda.criar", status="erro", erro="Estoque insuficiente")
    erros = observability.ultimos_erros()
    assert len(erros) == 1
    assert erros[0]["operacao"] == "venda.criar"
    assert erros[0]["erro"] == "Estoque insuficiente"
    assert len(observability.ler_eventos()) == 2
    assert len(observability.ler_eventos(somente_erros=True)) == 1


def test_log_em_arquivo_e_json_lines(logs):
    observability.registrar_operacao(
        "estoque.ajustar", usuario="Estoquista", duracao_ms=3.0)
    arquivo = logs / "zion.log"
    assert arquivo.exists()
    linhas = arquivo.read_text(encoding="utf-8").splitlines()
    assert len(linhas) == 1
    evento = json.loads(linhas[0])
    assert evento["operacao"] == "estoque.ajustar"
    assert evento["usuario"] == "Estoquista"
    assert evento["status"] == "ok"


def test_medir_ok_e_erro(logs):
    with observability.medir("teste.ok", usuario="admin"):
        pass
    with pytest.raises(ValueError, match="falhou de propósito"):
        with observability.medir("teste.erro", usuario="admin"):
            raise ValueError("falhou de propósito")
    assert observability.tempo_medio_ms("teste.ok") is not None
    assert observability.tempo_medio_ms("teste.ok") >= 0
    assert observability.erros_por_operacao() == {"teste.erro": 1}
    assert observability.tempo_medio_ms("operacao-inexistente") is None


def test_reset_limpa_memoria_e_arquivo(logs):
    observability.registrar_operacao("venda.criar")
    assert observability.ler_eventos()
    observability.reset()
    assert observability.ler_eventos() == []
    assert observability.get_log_dir() is None


def test_default_log_dir_memoria_e_caminho():
    assert observability.default_log_dir(":memory:") is None
    pasta = observability.default_log_dir("/tmp/loja/zion.db")
    assert str(pasta).endswith("logs")


# ---------------------------------------------------------------------------
# Observabilidade — métricas
# ---------------------------------------------------------------------------

def test_resumo_metricas_apos_venda(conn, logs):
    admin = usuario(conn, "admin", "1234")
    venda_granel(conn, admin)
    resumo = observability.resumo_metricas(conn, dias=7)
    assert resumo["vendas_hoje"]["qtd"] == 1
    assert resumo["vendas_hoje"]["total"] == pytest.approx(29.75)
    assert resumo["ticket_medio_hoje"] == pytest.approx(29.75)
    assert resumo["vendas_periodo"]["qtd"] == 1
    # A venda passou pelo decorador: há medição de tempo do PDV.
    assert resumo["tempo_medio_pdv_ms"] is not None
    assert resumo["tempo_medio_pdv_ms"] >= 0
    assert resumo["total_operacoes"] >= 2  # abrir caixa + venda
    assert resumo["total_erros"] == 0
    assert resumo["taxa_erro_pct"] == 0.0
    assert resumo["caixa_aberto"] is True
    assert len(resumo["vendas_por_dia"]) == 7
    assert resumo["vendas_por_dia"][-1]["qtd"] == 1


def test_resumo_metricas_conta_erros(conn, logs):
    admin = usuario(conn, "admin", "1234")
    caixa = usuario(conn, "caixa", "3456")
    with pytest.raises(PermissionError):
        # Estoquista não pode abrir caixa: erro registrado via decorador.
        open_cash_register(conn, usuario(conn, "estoquista", "4567"), 10.0)
    resumo = observability.resumo_metricas(conn, dias=7)
    assert resumo["total_erros"] == 1
    assert resumo["erros_por_operacao"] == {"caixa.abrir": 1}
    assert resumo["taxa_erro_pct"] == 100.0


def test_vendas_por_dia_inclui_dias_sem_venda(conn):
    dias = observability.vendas_por_dia(conn, dias=3)
    assert len(dias) == 3
    assert all(d["qtd"] == 0 and d["total"] == 0.0 for d in dias)


# ---------------------------------------------------------------------------
# Guardrails — CPF/CNPJ/e-mail/PIN
# ---------------------------------------------------------------------------

def test_validar_cpf_ok_e_formatado():
    assert validar_cpf("52998224725") == "52998224725"
    assert validar_cpf(CPF_VALIDO) == "52998224725"


def test_validar_cpf_invalido():
    for invalido in ("123", "11111111111", "00000000000", CPF_DV_ERRADO,
                     "5299822472a"):
        with pytest.raises(ValueError, match="CPF inválido"):
            validar_cpf(invalido)


def test_validar_cnpj_ok_e_formatado():
    assert validar_cnpj("11222333000181") == "11222333000181"
    assert validar_cnpj(CNPJ_VALIDO) == "11222333000181"


def test_validar_cnpj_invalido():
    for invalido in ("123", "11111111111111", CNPJ_DV_ERRADO):
        with pytest.raises(ValueError, match="CNPJ inválido"):
            validar_cnpj(invalido)


def test_validar_cpf_cnpj_aceita_os_dois():
    assert validar_cpf_cnpj(CPF_VALIDO) == "52998224725"
    assert validar_cpf_cnpj(CNPJ_VALIDO) == "11222333000181"
    with pytest.raises(ValueError, match="CPF/CNPJ inválido"):
        validar_cpf_cnpj("1234567890")  # 10 dígitos: nem CPF nem CNPJ


def test_validar_email():
    assert validar_email(" loja@garcia.com ") == "loja@garcia.com"
    for invalido in ("sem-arroba", "a@b", "a@.com", "@garcia.com", "a b@c.com"):
        with pytest.raises(ValueError, match="E-mail inválido"):
            validar_email(invalido)


def test_validar_pin():
    assert validar_pin("1234") == "1234"
    assert validar_pin("12345678") == "12345678"
    assert validar_pin("", obrigatorio=False) == ""
    for invalido in ("123", "123456789", "12a4"):
        with pytest.raises(ValueError, match="PIN inválido"):
            validar_pin(invalido)
    # Só espaços vira vazio: mesma mensagem de PIN ausente.
    with pytest.raises(ValueError, match="Informe o PIN"):
        validar_pin("    ")
    with pytest.raises(ValueError, match="Informe o PIN"):
        validar_pin("", obrigatorio=True)


# ---------------------------------------------------------------------------
# Guardrails — produtos
# ---------------------------------------------------------------------------

def test_validar_produto_rejeita_negativos_e_unidade(conn):
    for campo, valor in (("cost_price", -1), ("sale_price", -0.01),
                         ("stock", -5), ("min_stock", -1)):
        with pytest.raises(ValueError, match="maior ou igual a zero"):
            validar_produto(produto_valido(**{campo: valor}))
    with pytest.raises(ValueError, match="Unidade inválida"):
        validar_produto(produto_valido(unit="litro"))
    with pytest.raises(ValueError, match="nome do produto"):
        validar_produto(produto_valido(name="   "))


def test_create_product_ok_e_duplicado_por_barcode(conn):
    admin = usuario(conn, "admin", "1234")
    criado = create_product(conn, admin, produto_valido())
    assert criado["name"] == "Ração Teste"
    assert criado["sale_price"] == 15.0
    with pytest.raises(ValueError, match="código de barras"):
        create_product(conn, admin, produto_valido(name="Outro nome"))


def test_create_product_sem_permissao_falha(conn):
    caixa = usuario(conn, "caixa", "3456")
    with pytest.raises(PermissionError):
        create_product(conn, caixa, produto_valido())


def test_update_product_valida_e_bloqueia_barcode_de_outro(conn):
    admin = usuario(conn, "admin", "1234")
    primeiro = create_product(conn, admin, produto_valido())
    segundo = create_product(
        conn, admin, produto_valido(name="Outro", barcode="7890000000002"))
    with pytest.raises(ValueError, match="código de barras"):
        update_product(conn, admin, segundo["id"],
                       produto_valido(name="Outro", barcode="7890000000001"))
    with pytest.raises(ValueError, match="maior ou igual a zero"):
        update_product(conn, admin, primeiro["id"],
                       produto_valido(sale_price=-5))
    atualizado = update_product(conn, admin, primeiro["id"],
                                produto_valido(sale_price=17.5))
    assert atualizado["sale_price"] == 17.5


# ---------------------------------------------------------------------------
# Guardrails — clientes, fornecedores e usuários
# ---------------------------------------------------------------------------

def test_create_customer_cpf_invalido_e_limite_negativo(conn):
    admin = usuario(conn, "admin", "1234")
    with pytest.raises(ValueError, match="CPF inválido"):
        create_customer(conn, admin, {
            "name": "Cliente", "cpf_cnpj": CPF_DV_ERRADO,
            "credit_limit": 100.0})
    with pytest.raises(ValueError, match="limite de fiado"):
        create_customer(conn, admin, {
            "name": "Cliente", "cpf_cnpj": CPF_VALIDO,
            "credit_limit": -10.0})
    criado = create_customer(conn, admin, {
        "name": "Cliente Válido", "cpf_cnpj": CPF_VALIDO,
        "phone": "(21) 99999-0000", "credit_limit": 200.0})
    assert criado["cpf_cnpj"] == "52998224725"
    assert criado["credit_limit"] == 200.0


def test_update_customer_valida_cpf(conn):
    admin = usuario(conn, "admin", "1234")
    criado = create_customer(conn, admin, {"name": "Cliente", "credit_limit": 0})
    with pytest.raises(ValueError, match="CPF inválido"):
        update_customer(conn, admin, criado["id"],
                        {"name": "Cliente", "cpf_cnpj": CPF_DV_ERRADO})
    with pytest.raises(ValueError, match="CPF/CNPJ inválido"):
        update_customer(conn, admin, criado["id"],
                        {"name": "Cliente", "cpf_cnpj": "123"})
    atualizado = update_customer(conn, admin, criado["id"],
                                 {"name": "Cliente", "cpf_cnpj": CNPJ_VALIDO,
                                  "credit_limit": 50.0})
    assert atualizado["cpf_cnpj"] == "11222333000181"


def test_create_supplier_email_e_cnpj_invalidos(conn):
    admin = usuario(conn, "admin", "1234")
    with pytest.raises(ValueError, match="E-mail inválido"):
        create_supplier(conn, admin, {
            "name": "Fornecedor", "email": "sem-arroba"})
    with pytest.raises(ValueError, match="CNPJ inválido"):
        create_supplier(conn, admin, {
            "name": "Fornecedor", "cnpj": CNPJ_DV_ERRADO})
    criado = create_supplier(conn, admin, {
        "name": "Fornecedor Válido", "cnpj": CNPJ_VALIDO,
        "email": "contato@fornecedor.com"})
    assert criado["cnpj"] == "11222333000181"


def test_create_user_pin_login_e_papel(conn):
    admin = usuario(conn, "admin", "1234")
    with pytest.raises(ValueError, match="PIN inválido"):
        create_user(conn, admin, {
            "name": "Novo", "username": "novo", "pin": "123",
            "role": "caixa"})
    with pytest.raises(ValueError, match="Login inválido"):
        create_user(conn, admin, {
            "name": "Novo", "username": "novo usuario", "pin": "1234",
            "role": "caixa"})
    with pytest.raises(ValueError, match="Papel inválido"):
        create_user(conn, admin, {
            "name": "Novo", "username": "novo", "pin": "1234",
            "role": "dono"})
    criado = create_user(conn, admin, {
        "name": "Novo Caixa", "username": "novo_caixa", "pin": "9876",
        "role": "caixa"})
    assert criado["username"] == "novo_caixa"
    assert authenticate(conn, "novo_caixa", "9876") is not None
    with pytest.raises(ValueError, match="login 'novo_caixa'"):
        create_user(conn, admin, {
            "name": "Outro", "username": "novo_caixa", "pin": "1111",
            "role": "caixa"})


def test_update_user_mantem_pin_quando_vazio_e_troca_quando_informado(conn):
    admin = usuario(conn, "admin", "1234")
    criado = create_user(conn, admin, {
        "name": "Usuário", "username": "usuario_teste", "pin": "2222",
        "role": "caixa"})
    atualizado = update_user(conn, admin, criado["id"], {
        "name": "Usuário Renomeado", "username": "usuario_teste",
        "pin": "", "role": "caixa"})
    assert atualizado["name"] == "Usuário Renomeado"
    assert authenticate(conn, "usuario_teste", "2222") is not None
    update_user(conn, admin, criado["id"], {
        "name": "Usuário", "username": "usuario_teste", "pin": "3333",
        "role": "caixa"})
    assert authenticate(conn, "usuario_teste", "3333") is not None
    assert authenticate(conn, "usuario_teste", "2222") is None


def test_admin_nao_pode_ser_desativado_nem_trocar_papel(conn):
    admin = usuario(conn, "admin", "1234")
    admin_id = admin["id"]
    with pytest.raises(ValueError, match="admin não pode ser desativado"):
        update_user(conn, admin, admin_id, {
            "name": "Administrador", "username": "admin", "pin": "",
            "role": "administrador", "active": False})
    with pytest.raises(ValueError, match="papel do usuário admin"):
        update_user(conn, admin, admin_id, {
            "name": "Administrador", "username": "admin", "pin": "",
            "role": "caixa"})


# ---------------------------------------------------------------------------
# Guardrails — estoque, financeiro e NFC-e
# ---------------------------------------------------------------------------

def test_ajuste_que_zeraria_estoque_negativo_falha(conn):
    estoquista = usuario(conn, "estoquista", "4567")
    produto = produto_por_nome(conn, "Sachê Cão Carne 100g")
    with pytest.raises(ValueError, match="estoque.*negativo"):
        adjust_stock(conn, estoquista, produto["id"], -99999, "Teste")


def test_lancamento_financeiro_sem_descricao_falha(conn):
    admin = usuario(conn, "admin", "1234")
    with pytest.raises(ValueError, match="descrição do lançamento"):
        add_finance_entry(conn, admin, "despesa", "Aluguel", "", 10.0)
    with pytest.raises(ValueError, match="categoria do lançamento"):
        add_finance_entry(conn, admin, "despesa", "  ", "Aluguel", 10.0)


def test_validar_emitente_nfce():
    valido = validar_emitente_nfce(
        {"cnpj": CNPJ_VALIDO, "nome": "Garcia Rações", "uf": "rj"})
    assert valido["cnpj"] == "11222333000181"
    assert valido["uf"] == "RJ"
    with pytest.raises(ValueError, match="CNPJ inválido"):
        validar_emitente_nfce({"cnpj": CNPJ_DV_ERRADO, "nome": "Loja"})
    # Em demonstração, CNPJ vazio é aceito; em produção, é obrigatório.
    assert validar_emitente_nfce({"nome": "Loja"})["cnpj"] == ""
    with pytest.raises(ValueError, match="CNPJ do emitente é obrigatório"):
        validar_emitente_nfce({"nome": "Loja"}, exigir_cnpj=True)
    with pytest.raises(ValueError, match="UF do emitente inválida"):
        validar_emitente_nfce({"cnpj": CNPJ_VALIDO, "uf": "RJJ"})


def test_validar_nfce_emissao():
    venda = {"total": 29.75, "items": [{"product_id": 1, "qty": 2.5}]}
    emitente = {"cnpj": CNPJ_VALIDO, "nome": "Garcia Rações", "uf": "RJ"}
    assert validar_nfce_emissao(
        venda, emitente, "homologacao", numero=1, serie=1)["uf"] == "RJ"
    # Demonstração sem CNPJ informado passa.
    assert validar_nfce_emissao(venda, {}, "homologacao")["cnpj"] == ""
    with pytest.raises(ValueError, match="total da venda"):
        validar_nfce_emissao({"total": 0, "items": [{"qty": 1}]},
                             emitente, "homologacao")
    with pytest.raises(ValueError, match="ao menos um item"):
        validar_nfce_emissao({"total": 10.0, "items": []},
                             emitente, "homologacao")
    with pytest.raises(ValueError, match="Ambiente de NFC-e inválido"):
        validar_nfce_emissao(venda, emitente, "teste")
    with pytest.raises(ValueError, match="série da NFC-e"):
        validar_nfce_emissao(venda, emitente, "homologacao", serie=1000)
    with pytest.raises(ValueError, match="CNPJ do emitente é obrigatório"):
        validar_nfce_emissao(venda, {}, "producao")
