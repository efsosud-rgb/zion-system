"""Importação de produtos por planilha (Excel/CSV) — Zion System.

Módulo puro (sem Tkinter, sem acesso direto ao banco): lê o arquivo,
detecta o mapeamento de colunas em pt-BR, normaliza os valores e classifica
cada linha como nova/atualizada/ignorada/duplicada. A gravação em si fica em
``zion.services.import_products``, que aplica permissões e auditoria.

Formatos:
- ``.xlsx`` — via openpyxl (import lazy: só é exigido quando um .xlsx é
  lido ou um modelo .xlsx é gerado);
- ``.csv`` — stdlib ``csv`` (delimitador ``;`` ou ``,`` detectado);
- ``.xls`` (Excel 97-2003, binário) — NÃO suportado sem dependência extra:
  ``read_spreadsheet`` levanta ValueError orientando a salvar como .xlsx
  ou .csv. Não usamos pandas para manter o app leve e offline.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from pathlib import Path

# ---------------------------------------------------------------------------
# Cabeçalhos do modelo e aliases de colunas (pt-BR)
# ---------------------------------------------------------------------------

TEMPLATE_HEADERS = [
    "Produto",
    "Código de barras",
    "Categoria",
    "Unidade",
    "Preço de custo",
    "Preço de venda",
    "Estoque",
    "Estoque mínimo",
    "Granel",
]

# Campo interno -> variações de cabeçalho aceitas (já normalizadas).
COLUMN_ALIASES = {
    "name": ("nome", "produto", "descricao", "item", "nomedoproduto"),
    "barcode": ("codigodebarras", "ean", "codigo", "cod", "codigoproduto",
                "gtin", "codigobarras", "ean13"),
    "category": ("categoria", "grupo", "departamento", "secao", "familia",
                 "linha"),
    "unit": ("unidade", "un", "und", "medida"),
    "cost_price": ("precodecusto", "custo", "precocompra", "valorcusto",
                   "custounitario", "precocusto"),
    "sale_price": ("precodevenda", "preco", "precovenda", "valorvenda",
                   "precofinal", "valor", "precounitario"),
    "stock": ("estoque", "saldo", "quantidade", "qtd", "estoqueatual",
              "saldoestoque", "qtde"),
    "min_stock": ("estoqueminimo", "minimo", "estoquemin", "qtdminima",
                  "estoqueminimo"),
    "bulk": ("granel", "agranel", "vendagranel", "fracionado", "porpeso",
             "pesavel", "avulso"),
}

# Campos que o modelo exporta, na ordem de exibição.
FIELDS = ("name", "barcode", "category", "unit", "cost_price", "sale_price",
          "stock", "min_stock", "bulk")

FIELD_LABELS = {
    "name": "Produto",
    "barcode": "Código de barras",
    "category": "Categoria",
    "unit": "Unidade",
    "cost_price": "Preço de custo",
    "sale_price": "Preço de venda",
    "stock": "Estoque",
    "min_stock": "Estoque mínimo",
    "bulk": "Granel",
}

UNIDADES_VALIDAS = ("kg", "un", "pct", "g")

_UNIDADE_SINONIMOS = {
    "unidade": "un", "unidades": "un", "und": "un", "uni": "un",
    "peca": "un", "peça": "un", "pacote": "pct", "pcte": "pct",
    "quilo": "kg", "quilos": "kg", "kilo": "kg", "kilos": "kg",
    "grama": "g", "gramas": "g",
}

_VALORES_SIM = {"sim", "s", "yes", "y", "true", "verdadeiro", "verdade",
                "1", "x", "ok"}
_VALORES_NAO = {"não", "nao", "n", "no", "false", "falso", "0"}


def _normalizar(texto) -> str:
    """Normaliza um cabeçalho/valor para comparação: minúsculas, sem
    acentos, sem espaços/pontuação."""
    if texto is None:
        return ""
    sem_acento = unicodedata.normalize(
        "NFKD", str(texto)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", sem_acento.lower())


# ---------------------------------------------------------------------------
# Leitura do arquivo
# ---------------------------------------------------------------------------

def read_spreadsheet(caminho):
    """Lê uma planilha e devolve ``(cabecalhos, linhas)``.

    ``cabecalhos``: lista de str (primeira linha não vazia).
    ``linhas``: lista de dicts ``{cabecalho: valor_bruto}``; linhas
    totalmente vazias são ignoradas. Valores numéricos de .xlsx chegam
    como int/float; de .csv, como str.
    """
    caminho = Path(caminho)
    sufixo = caminho.suffix.lower()
    if sufixo == ".xlsx":
        return _ler_xlsx(caminho)
    if sufixo == ".csv":
        return _ler_csv(caminho)
    if sufixo == ".xls":
        raise ValueError(
            "Arquivos .xls (Excel 97-2003) não são suportados. Abra o arquivo"
            " no Excel/LibreOffice e salve como .xlsx ou .csv, depois importe"
            " novamente.")
    raise ValueError(
        f"Formato não suportado: {caminho.suffix or '(sem extensão)'}."
        " Use .xlsx ou .csv.")


def _ler_xlsx(caminho):
    try:
        import openpyxl
    except ImportError:
        raise ValueError(
            "Para importar .xlsx é preciso do pacote openpyxl."
            " Ele já vem no instalador do Zion System; se você está rodando"
            " o código-fonte, instale com: pip install openpyxl")
    livro = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    planilha = livro.active
    linhas_brutas = list(planilha.iter_rows(values_only=True))
    livro.close()
    if not linhas_brutas:
        raise ValueError("A planilha está vazia.")
    cabecalhos = ["" if c is None else str(c).strip()
                  for c in linhas_brutas[0]]
    while cabecalhos and not cabecalhos[-1]:
        cabecalhos.pop()
    if not any(cabecalhos):
        raise ValueError(
            "Não foi encontrada uma linha de cabeçalho na planilha.")
    linhas = []
    for valores in linhas_brutas[1:]:
        if all(v is None or str(v).strip() == "" for v in valores):
            continue
        linha = {}
        for i, cab in enumerate(cabecalhos):
            if cab:
                linha[cab] = valores[i] if i < len(valores) else None
        linhas.append(linha)
    return cabecalhos, linhas


def _ler_csv(caminho):
    try:
        texto = caminho.read_bytes()
    except OSError as exc:
        raise ValueError(f"Não foi possível ler o arquivo: {exc}")
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            conteudo = texto.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    amostra = conteudo[:4096]
    try:
        delimitador = csv.Sniffer().sniff(amostra, delimiters=";,").delimiter
    except csv.Error:
        delimitador = ";" if ";" in amostra.splitlines()[0] else ","
    leitor = csv.DictReader(conteudo.splitlines(), delimiter=delimitador)
    if not leitor.fieldnames:
        raise ValueError("O arquivo CSV está vazio.")
    cabecalhos = [c.strip() if c else "" for c in leitor.fieldnames]
    linhas = []
    for registro in leitor:
        if registro is None:
            continue
        if all(v is None or str(v).strip() == ""
               for v in registro.values()):
            continue
        linhas.append({c: registro.get(c) for c in cabecalhos if c})
    if not any(cabecalhos):
        raise ValueError(
            "Não foi encontrada uma linha de cabeçalho no arquivo CSV.")
    return cabecalhos, linhas


# ---------------------------------------------------------------------------
# Mapeamento de colunas
# ---------------------------------------------------------------------------

def detect_mapping(cabecalhos):
    """Detecta o mapeamento campo -> cabeçalho a partir dos aliases.

    Devolve ``{campo: cabecalho_ou_None}``. Um cabeçalho só é usado uma vez
    (o primeiro campo que casa com ele fica com ele).
    """
    normalizados = {_normalizar(c): c for c in cabecalhos if c}
    usados = set()
    mapeamento = {}
    for campo in FIELDS:
        encontrado = None
        for alias in COLUMN_ALIASES[campo]:
            cab = normalizados.get(alias)
            if cab is not None and cab not in usados:
                encontrado = cab
                break
        mapeamento[campo] = encontrado
        if encontrado is not None:
            usados.add(encontrado)
    return mapeamento


# ---------------------------------------------------------------------------
# Parse tolerante a valores brasileiros
# ---------------------------------------------------------------------------

def parse_numero_br(valor, campo="valor"):
    """Converte um valor em float, aceitando o formato brasileiro.

    Aceita int/float, ``"7,20"``, ``"R$ 12,90"``, ``"1.234,56"`` e
    ``"12.90"``. Célula vazia devolve None. Levanta ValueError se o valor
    não for um número.
    """
    if valor is None:
        return None
    if isinstance(valor, bool):
        raise ValueError(f"{campo}: valor inválido ({valor!r}).")
    if isinstance(valor, (int, float)):
        return round(float(valor), 2)
    texto = str(valor).strip().replace("R$", "").replace(" ", "")
    if texto == "":
        return None
    # Parênteses indicam negativo em algumas planilhas: (12,90) = -12,90.
    negativo = texto.startswith("(") and texto.endswith(")")
    texto = texto.strip("()")
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        numero = float(texto)
    except ValueError:
        raise ValueError(f"{campo}: valor inválido ({valor!r})."
                         " Use o formato 1234,56.")
    return round(-numero if negativo else numero, 2)


def parse_codigo_barras(valor):
    """Normaliza um código de barras para str.

    Números vindos do Excel (``7891000000011.0``) viram ``"7891000000011"``.
    Célula vazia devolve None.
    """
    if valor is None:
        return None
    if isinstance(valor, bool):
        raise ValueError(f"Código de barras inválido ({valor!r}).")
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    if isinstance(valor, int):
        return str(valor)
    texto = str(valor).strip()
    if texto == "":
        return None
    if texto.endswith(".0") and texto[:-2].isdigit():
        texto = texto[:-2]
    return texto


def parse_granel(valor):
    """Converte sim/não (e variações) em bool. Célula vazia devolve None."""
    if valor is None:
        return None
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)):
        if valor == 1:
            return True
        if valor == 0:
            return False
        raise ValueError(f"Granel: valor inválido ({valor!r}). Use sim/não.")
    texto = _normalizar(valor)
    if texto == "":
        return None
    if texto in _VALORES_SIM:
        return True
    if texto in _VALORES_NAO:
        return False
    raise ValueError(
        f"Granel: valor inválido ({valor!r}). Use sim ou não.")


def parse_unidade(valor):
    """Normaliza a unidade para kg/un/pct/g. Célula vazia devolve None."""
    if valor is None:
        return None
    if isinstance(valor, (int, float)):
        raise ValueError(f"Unidade inválida ({valor!r}). Use kg, un, pct ou g.")
    texto = str(valor).strip().lower()
    if texto == "":
        return None
    normalizado = _normalizar(texto)
    if normalizado in UNIDADES_VALIDAS:
        return normalizado
    if normalizado in _UNIDADE_SINONIMOS:
        return _UNIDADE_SINONIMOS[normalizado]
    raise ValueError(
        f"Unidade inválida ({valor!r}). Use kg, un, pct ou g.")


# ---------------------------------------------------------------------------
# Normalização das linhas
# ---------------------------------------------------------------------------

def normalize_rows(cabecalhos, linhas_brutas, mapeamento):
    """Normaliza as linhas brutas em dicts de produto.

    Devolve ``(produtos, erros)``. ``produtos`` é uma lista de dicts com as
    chaves de ``FIELDS`` (valores ausentes = None) mais ``"_linha"`` (número
    da linha na planilha, contando o cabeçalho como linha 1). Linhas
    inválidas vão para ``erros`` como ``{"linha": n, "produto": nome,
    "erro": mensagem}`` sem abortar o resto.
    """
    if not mapeamento.get("name"):
        raise ValueError(
            "Não foi possível identificar a coluna de nome do produto."
            " Verifique o cabeçalho (ex.: 'Produto' ou 'Nome') ou corrija"
            " o mapeamento antes de importar.")
    produtos, erros = [], []
    for indice, bruta in enumerate(linhas_brutas):
        numero_linha = indice + 2  # linha 1 é o cabeçalho
        nome_bruto = bruta.get(mapeamento["name"])
        nome = str(nome_bruto).strip() if nome_bruto is not None else ""
        try:
            produto = _normalizar_linha(bruta, mapeamento, nome)
        except ValueError as exc:
            erros.append({"linha": numero_linha, "produto": nome,
                          "erro": str(exc)})
            continue
        produto["_linha"] = numero_linha
        produtos.append(produto)
    return produtos, erros


def _normalizar_linha(bruta, mapeamento, nome):
    if not nome:
        raise ValueError("Nome do produto vazio.")
    def _valor(campo):
        cab = mapeamento.get(campo)
        return bruta.get(cab) if cab else None

    custo = parse_numero_br(_valor("cost_price"), "Preço de custo")
    venda = parse_numero_br(_valor("sale_price"), "Preço de venda")
    estoque = parse_numero_br(_valor("stock"), "Estoque")
    minimo = parse_numero_br(_valor("min_stock"), "Estoque mínimo")
    for rotulo, valor in (("Preço de custo", custo), ("Preço de venda", venda),
                          ("Estoque", estoque), ("Estoque mínimo", minimo)):
        if valor is not None and valor < 0:
            raise ValueError(f"{rotulo} não pode ser negativo ({valor:g}).")
    granel = parse_granel(_valor("bulk"))
    unidade = parse_unidade(_valor("unit"))
    if unidade is None and granel:
        unidade = "kg"
    categoria = _valor("category")
    return {
        "name": nome,
        "barcode": parse_codigo_barras(_valor("barcode")),
        "category": str(categoria).strip() if categoria is not None else "",
        "unit": unidade,
        "cost_price": custo,
        "sale_price": venda,
        "stock": estoque,
        "min_stock": minimo,
        "bulk": granel,
    }


# ---------------------------------------------------------------------------
# Classificação (novos / atualizados / ignorados / duplicados)
# ---------------------------------------------------------------------------

def _chave_dedup(produto):
    """Chave de deduplicação dentro da planilha: código de barras, ou o
    nome exato em minúsculas quando não há código."""
    if produto.get("barcode"):
        return ("barcode", produto["barcode"])
    return ("nome", produto["name"].strip().lower())


def classify_products(conn, produtos, only_new=False):
    """Classifica cada produto normalizado antes de gravar.

    - deduplica linhas repetidas da planilha (a última ocorrência vence);
    - casa com o cadastro por código de barras (reativa inativo) e, sem
      código, por nome exato sem diferenciar maiúsculas/minúsculas;
    - com ``only_new=True``, existentes viram "ignorar" em vez de
      "atualizar".

    Devolve ``(classificados, resumo)``. Cada item classificado tem
    ``produto``, ``acao`` ("criar"/"atualizar"/"ignorar"),
    ``existente_id`` e ``duplicado`` (True quando a linha foi descartada
    por repetir outra da planilha).
    """
    vistos = {}
    classificados = []
    resumo = {"novos": 0, "atualizados": 0, "ignorados": 0, "duplicados": 0}
    for produto in produtos:
        chave = _chave_dedup(produto)
        item = {"produto": produto, "acao": None,
                "existente_id": None, "duplicado": False}
        if chave in vistos:
            vistos[chave]["duplicado"] = True
            resumo["duplicados"] += 1
        vistos[chave] = item
        classificados.append(item)
    # A última ocorrência de cada chave é a válida; as anteriores marcadas
    # como duplicadas saem da importação.
    validos = [c for c in classificados if not c["duplicado"]]
    for item in validos:
        produto = item["produto"]
        existente = _buscar_existente(conn, produto)
        if existente is None:
            item["acao"] = "criar"
            resumo["novos"] += 1
        elif only_new:
            item["acao"] = "ignorar"
            item["existente_id"] = existente["id"]
            resumo["ignorados"] += 1
        else:
            item["acao"] = "atualizar"
            item["existente_id"] = existente["id"]
            resumo["atualizados"] += 1
    return classificados, resumo


def _buscar_existente(conn, produto):
    """Busca o produto já cadastrado: primeiro por código de barras, depois
    por nome exato (case-insensitive). Devolve a linha ou None."""
    if produto.get("barcode"):
        linha = conn.execute(
            "SELECT * FROM products WHERE barcode = ?",
            (produto["barcode"],)).fetchone()
        if linha is not None:
            return linha
    linha = conn.execute(
        "SELECT * FROM products WHERE active = 1"
        " AND LOWER(name) = LOWER(?)",
        (produto["name"],)).fetchone()
    return linha


# ---------------------------------------------------------------------------
# Arquivo modelo
# ---------------------------------------------------------------------------

def build_template(caminho):
    """Gera o arquivo modelo com os cabeçalhos esperados e uma linha de
    exemplo. ``.xlsx`` (openpyxl) ou ``.csv`` (stdlib)."""
    caminho = Path(caminho)
    exemplo = ["Ração Cão Adulto Granel", "7891000000110", "Ração a Granel",
               "kg", "7,20", "11,90", "120", "20", "sim"]
    if caminho.suffix.lower() == ".xlsx":
        try:
            import openpyxl
        except ImportError:
            raise ValueError(
                "Para gerar o modelo .xlsx é preciso do pacote openpyxl."
                " Gere o modelo .csv ou instale com: pip install openpyxl")
        livro = openpyxl.Workbook()
        planilha = livro.active
        planilha.title = "Produtos"
        planilha.append(TEMPLATE_HEADERS)
        planilha.append(exemplo)
        for coluna in range(1, len(TEMPLATE_HEADERS) + 1):
            planilha.column_dimensions[
                openpyxl.utils.get_column_letter(coluna)].width = 18
        livro.save(caminho)
        return caminho
    if caminho.suffix.lower() == ".csv":
        with open(caminho, "w", newline="", encoding="utf-8-sig") as arquivo:
            escritor = csv.writer(arquivo, delimiter=";")
            escritor.writerow(TEMPLATE_HEADERS)
            escritor.writerow(exemplo)
        return caminho
    raise ValueError("O modelo pode ser .xlsx ou .csv.")
