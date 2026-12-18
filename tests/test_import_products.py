"""Testes da importação de produtos por planilha (pytest, sem Tkinter).

Cobre: leitura .xlsx/.csv, mapeamento automático de colunas pt-BR,
parse tolerante a valores brasileiros, criação (inclusive a granel),
atualização por EAN e por nome, deduplicação, "somente novos",
"desativar fora da planilha", movimento de estoque/auditoria e linhas
inválidas que não abortam o resto.
"""

from __future__ import annotations

import csv

import pytest

from zion import import_products
from zion.db import get_connection, init_db
from zion.seed import seed_demo_data
from zion.services import authenticate, import_products as importar


@pytest.fixture()
def conn():
    """Banco em memória, inicializado e populado com os dados de demonstração."""
    conexao = get_connection(":memory:")
    init_db(conexao)
    seed_demo_data(conexao)
    yield conexao
    conexao.close()


@pytest.fixture()
def admin(conn):
    user = authenticate(conn, "admin", "1234")
    assert user is not None
    return user


def _escrever_xlsx(caminho, cabecalhos, linhas):
    import openpyxl
    livro = openpyxl.Workbook()
    planilha = livro.active
    planilha.append(cabecalhos)
    for linha in linhas:
        planilha.append(linha)
    livro.save(caminho)
    return caminho


def _importar_arquivo(conn, admin, caminho, **opcoes):
    cabecalhos, brutas = import_products.read_spreadsheet(caminho)
    mapeamento = import_products.detect_mapping(cabecalhos)
    produtos, erros = import_products.normalize_rows(
        cabecalhos, brutas, mapeamento)
    relatorio = importar(conn, admin, produtos, **opcoes)
    return produtos, erros, relatorio


def _produto(conn, nome):
    linha = conn.execute(
        "SELECT * FROM products WHERE name = ?", (nome,)).fetchone()
    return dict(linha) if linha is not None else None


CABECALHOS = ["Produto", "Código de barras", "Categoria", "Unidade",
              "Preço de custo", "Preço de venda", "Estoque",
              "Estoque mínimo", "Granel"]


# ---------------------------------------------------------------------------
# Leitura e mapeamento
# ---------------------------------------------------------------------------

def test_detect_mapping_variacoes_pt_br():
    cabecalhos = ["Nome", "EAN", "Grupo", "Preço", "Qtd", "Custo"]
    mapa = import_products.detect_mapping(cabecalhos)
    assert mapa["name"] == "Nome"
    assert mapa["barcode"] == "EAN"
    assert mapa["category"] == "Grupo"
    assert mapa["sale_price"] == "Preço"
    assert mapa["stock"] == "Qtd"
    assert mapa["cost_price"] == "Custo"
    assert mapa["unit"] is None  # sem coluna de unidade: fica sem mapear


def test_ler_xlsx_e_csv(tmp_path):
    xlsx = _escrever_xlsx(tmp_path / "produtos.xlsx", CABECALHOS, [
        ["Ração Teste", "123", "Ração", "pct", 10, 20, 5, 1, "não"],
    ])
    cab, linhas = import_products.read_spreadsheet(xlsx)
    assert cab == CABECALHOS
    assert linhas[0]["Produto"] == "Ração Teste"

    csv_path = tmp_path / "produtos.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as arquivo:
        escritor = csv.writer(arquivo, delimiter=";")
        escritor.writerow(CABECALHOS)
        escritor.writerow(["Ração CSV", "456", "Ração", "pct", 10, 20, 5, 1, "não"])
    cab, linhas = import_products.read_spreadsheet(csv_path)
    assert linhas[0]["Produto"] == "Ração CSV"
    assert linhas[0]["Código de barras"] == "456"


def test_ler_xls_antigo_rejeitado_com_orientacao(tmp_path):
    caminho = tmp_path / "produtos.xls"
    caminho.write_bytes(b"\xd0\xcf\x11\xe0")
    with pytest.raises(ValueError, match="\\.xls.*não são suportados"):
        import_products.read_spreadsheet(caminho)


def test_ler_formato_desconhecido_falha(tmp_path):
    caminho = tmp_path / "produtos.txt"
    caminho.write_text("nada")
    with pytest.raises(ValueError, match="Formato não suportado"):
        import_products.read_spreadsheet(caminho)


# ---------------------------------------------------------------------------
# Parse tolerante a valores brasileiros
# ---------------------------------------------------------------------------

def test_parse_valores_brasileiros():
    assert import_products.parse_numero_br("7,20") == 7.20
    assert import_products.parse_numero_br("R$ 12,90") == 12.90
    assert import_products.parse_numero_br("1.234,56") == 1234.56
    assert import_products.parse_numero_br("12.90") == 12.90
    assert import_products.parse_numero_br(7.2) == 7.2
    assert import_products.parse_numero_br("") is None
    assert import_products.parse_numero_br(None) is None
    with pytest.raises(ValueError):
        import_products.parse_numero_br("abc")


def test_normalize_aceita_valores_brasileiros_e_granel():
    produtos, erros = import_products.normalize_rows(
        CABECALHOS,
        [{"Produto": "Ração Granel Nova", "Código de barras": 7891000000999,
          "Categoria": "Ração a Granel", "Unidade": "kg",
          "Preço de custo": "7,20", "Preço de venda": "R$ 12,90",
          "Estoque": "50,5", "Estoque mínimo": "10", "Granel": "sim"}],
        import_products.detect_mapping(CABECALHOS))
    assert erros == []
    p = produtos[0]
    assert p["cost_price"] == 7.20
    assert p["sale_price"] == 12.90
    assert p["stock"] == 50.5
    assert p["bulk"] is True
    assert p["unit"] == "kg"
    assert p["barcode"] == "7891000000999"  # número do Excel vira str


def test_normalize_granel_sem_unidade_vira_kg():
    produtos, erros = import_products.normalize_rows(
        CABECALHOS,
        [{"Produto": "Farelo", "Granel": "sim"}],
        import_products.detect_mapping(CABECALHOS))
    assert erros == []
    assert produtos[0]["unit"] == "kg"
    assert produtos[0]["bulk"] is True


def test_normalize_linha_invalida_vai_para_erros_sem_abortar():
    produtos, erros = import_products.normalize_rows(
        CABECALHOS,
        [{"Produto": "Válido 1", "Preço de venda": "10,00"},
         {"Produto": "Com Preço Ruim", "Preço de venda": "dez reais"},
         {"Produto": "", "Preço de venda": "5,00"},
         {"Produto": "Válido 2", "Preço de venda": "20,00"}],
        import_products.detect_mapping(CABECALHOS))
    assert [p["name"] for p in produtos] == ["Válido 1", "Válido 2"]
    assert len(erros) == 2
    assert erros[0]["linha"] == 3
    assert "dez reais" in erros[0]["erro"]
    assert erros[1]["linha"] == 4
    assert "vazio" in erros[1]["erro"]


def test_normalize_sem_coluna_de_nome_falha():
    with pytest.raises(ValueError, match="coluna de nome"):
        import_products.normalize_rows(
            ["EAN", "Preço"], [{"EAN": "123", "Preço": "10"}],
            import_products.detect_mapping(["EAN", "Preço"]))


# ---------------------------------------------------------------------------
# Importação: criar / atualizar / deduplicar
# ---------------------------------------------------------------------------

def test_criar_novo_a_granel_por_xlsx(conn, admin, tmp_path):
    caminho = _escrever_xlsx(tmp_path / "novos.xlsx", CABECALHOS, [
        ["Ração Nova Granel", "7891000000999", "Ração a Granel", "kg",
         "7,20", "R$ 12,90", "50,5", "10", "sim"],
    ])
    produtos, erros, relatorio = _importar_arquivo(conn, admin, caminho)
    assert erros == []
    assert relatorio == {"criados": 1, "atualizados": 0, "ignorados": 0,
                         "duplicados": 0, "desativados": 0, "erros": []}
    p = _produto(conn, "Ração Nova Granel")
    assert p is not None
    assert p["bulk"] == 1 and p["unit"] == "kg"
    assert p["cost_price"] == 7.20 and p["sale_price"] == 12.90
    assert p["stock"] == 50.5 and p["min_stock"] == 10.0
    # Estoque inicial registrado como movimento de entrada.
    move = conn.execute(
        "SELECT * FROM stock_moves WHERE product_id = ? AND type = 'entrada'",
        (p["id"],)).fetchone()
    assert move is not None and move["qty"] == 50.5
    # Auditoria da importação registrada.
    assert conn.execute(
        "SELECT COUNT(*) AS n FROM audit_log WHERE action = 'produto.importar'"
    ).fetchone()["n"] == 1


def test_atualizar_existente_por_ean(conn, admin, tmp_path):
    antes = _produto(conn, "Sachê Cão Carne 100g")
    caminho = _escrever_xlsx(tmp_path / "atualizar.xlsx", CABECALHOS, [
        ["Sachê Cão Carne 100g", "7891000000059", "Sachês", "un",
         "2,00", "3,99", "200", "30", "não"],
    ])
    _produtos, erros, relatorio = _importar_arquivo(conn, admin, caminho)
    assert erros == []
    assert relatorio["criados"] == 0 and relatorio["atualizados"] == 1
    depois = _produto(conn, "Sachê Cão Carne 100g")
    assert depois["id"] == antes["id"]  # mesmo produto, não duplicado
    assert depois["sale_price"] == 3.99 and depois["cost_price"] == 2.00
    assert depois["stock"] == 200
    # Mudança de estoque registrada como ajuste (200 − 120 = +80).
    move = conn.execute(
        "SELECT * FROM stock_moves WHERE product_id = ? AND type = 'ajuste'"
        " ORDER BY id DESC LIMIT 1", (depois["id"],)).fetchone()
    assert move is not None and move["qty"] == 80
    assert move["reason"] == "Importação Excel"


def test_atualizar_por_nome_quando_sem_codigo(conn, admin, tmp_path):
    caminho = _escrever_xlsx(tmp_path / "nome.xlsx", CABECALHOS, [
        ["sachê cão carne 100g", "", "Sachês", "un", "1,80", "3,49",
         "130", "30", "não"],  # nome em minúsculas, sem código
    ])
    _produtos, erros, relatorio = _importar_arquivo(conn, admin, caminho)
    assert erros == []
    assert relatorio["atualizados"] == 1 and relatorio["criados"] == 0
    assert _produto(conn, "Sachê Cão Carne 100g")["stock"] == 130


def test_atualizar_sem_mudar_estoque_nao_registra_movimento(conn, admin):
    p = _produto(conn, "Sachê Cão Carne 100g")
    produtos = [{"name": "Sachê Cão Carne 100g", "barcode": "7891000000059",
                 "category": "Sachês", "unit": "un", "cost_price": 1.80,
                 "sale_price": 3.99, "stock": p["stock"], "min_stock": 30,
                 "bulk": False, "_linha": 2}]
    relatorio = importar(conn, admin, produtos)
    assert relatorio["atualizados"] == 1
    assert conn.execute(
        "SELECT COUNT(*) AS n FROM stock_moves WHERE product_id = ?"
        " AND type = 'ajuste'", (p["id"],)).fetchone()["n"] == 0


def test_deduplicar_linhas_repetidas_ultima_vence(conn, admin, tmp_path):
    caminho = _escrever_xlsx(tmp_path / "dup.xlsx", CABECALHOS, [
        ["Produto Dup", "111", "Teste", "un", "1,00", "2,00", "10", "0", "não"],
        ["Produto Dup", "111", "Teste", "un", "1,00", "2,50", "20", "0", "não"],
    ])
    _produtos, erros, relatorio = _importar_arquivo(conn, admin, caminho)
    assert erros == []
    assert relatorio["criados"] == 1 and relatorio["duplicados"] == 1
    p = _produto(conn, "Produto Dup")
    assert p["sale_price"] == 2.50 and p["stock"] == 20  # última linha venceu


def test_somente_novos_ignora_existente(conn, admin, tmp_path):
    caminho = _escrever_xlsx(tmp_path / "novos.xlsx", CABECALHOS, [
        ["Sachê Cão Carne 100g", "7891000000059", "Sachês", "un",
         "9,99", "9,99", "999", "30", "não"],
        ["Produto Realmente Novo", "222", "Teste", "un",
         "1,00", "2,00", "5", "0", "não"],
    ])
    _produtos, erros, relatorio = _importar_arquivo(
        conn, admin, caminho, only_new=True)
    assert relatorio == {"criados": 1, "atualizados": 0, "ignorados": 1,
                         "duplicados": 0, "desativados": 0, "erros": []}
    # O existente não foi tocado.
    assert _produto(conn, "Sachê Cão Carne 100g")["sale_price"] == 3.49
    assert _produto(conn, "Produto Realmente Novo") is not None


def test_desativar_produtos_fora_da_planilha(conn, admin, tmp_path):
    caminho = _escrever_xlsx(tmp_path / "migracao.xlsx", CABECALHOS, [
        ["Produto Migrado", "333", "Teste", "un", "1,00", "2,00", "5", "0", "não"],
    ])
    _produtos, erros, relatorio = _importar_arquivo(
        conn, admin, caminho, deactivate_missing=True)
    assert relatorio["criados"] == 1
    assert relatorio["desativados"] == 15  # os 15 de demonstração saíram
    assert conn.execute(
        "SELECT COUNT(*) AS n FROM products WHERE active = 1"
    ).fetchone()["n"] == 1
    assert _produto(conn, "Sachê Cão Carne 100g")["active"] == 0


def test_linha_invalida_nao_aborta_importacao(conn, admin, tmp_path):
    caminho = _escrever_xlsx(tmp_path / "erros.xlsx", CABECALHOS, [
        ["Produto Bom", "444", "Teste", "un", "1,00", "2,00", "5", "0", "não"],
        ["Produto Ruim", "555", "Teste", "un", "1,00", "preço ruim", "5", "0", "não"],
        ["Produto Bom 2", "666", "Teste", "un", "1,00", "3,00", "5", "0", "não"],
    ])
    _produtos, erros, relatorio = _importar_arquivo(conn, admin, caminho)
    assert len(erros) == 1
    assert erros[0]["linha"] == 3
    assert relatorio["criados"] == 2
    assert _produto(conn, "Produto Bom") is not None
    assert _produto(conn, "Produto Bom 2") is not None
    assert _produto(conn, "Produto Ruim") is None


def test_importar_sem_permissao_falha(conn):
    caixa = authenticate(conn, "caixa", "3456")
    assert caixa is not None
    with pytest.raises(PermissionError):
        importar(conn, caixa, [{"name": "X", "barcode": None,
                                "category": "", "unit": "un",
                                "cost_price": 1.0, "sale_price": 2.0,
                                "stock": 1, "min_stock": 0, "bulk": False,
                                "_linha": 2}])


# ---------------------------------------------------------------------------
# Arquivo modelo
# ---------------------------------------------------------------------------

def test_modelo_xlsx_e_csv(tmp_path):
    xlsx = tmp_path / "modelo.xlsx"
    import_products.build_template(xlsx)
    cab, linhas = import_products.read_spreadsheet(xlsx)
    assert cab == import_products.TEMPLATE_HEADERS
    assert linhas[0]["Produto"] == "Ração Cão Adulto Granel"
    assert linhas[0]["Granel"] == "sim"

    csv_path = tmp_path / "modelo.csv"
    import_products.build_template(csv_path)
    cab, linhas = import_products.read_spreadsheet(csv_path)
    assert cab == import_products.TEMPLATE_HEADERS
    assert linhas[0]["Produto"] == "Ração Cão Adulto Granel"
