"""Impressora de cupom do Zion System.

Dois backends:
- ``SystemPrinter``: grava o cupom em arquivo .txt na pasta do app e, no
  Windows, tenta abrir o diálogo de impressão do sistema.
- ``EscposPrinter``: usa python-escpos (import opcional) para impressora
  térmica USB/rede; sem a lib instalada, delega para ``SystemPrinter``.

O import de ``python-escpos`` é opcional: sem a lib, o app continua abrindo
e imprimindo via arquivo/diálogo do sistema.

Importante: o ``except`` captura ``OSError`` além de ``ImportError``.
No .exe (PyInstaller) o import do escpos pode levantar ``FileNotFoundError``
(um ``OSError``) quando um arquivo de dados da lib — ex.
``capabilities.json`` — não foi empacotado: sem isso o app morria na
importação, antes mesmo de abrir a tela de login (bug da v1.4.0, corrigido
na v1.4.1). Um escpos quebrado ou incompleto nunca pode matar o app: ele
cai para o ``SystemPrinter``.
"""

import os
from datetime import datetime
from pathlib import Path

try:
    from escpos import printer as escpos_printer  # python-escpos (opcional)
except (ImportError, OSError):  # sem a lib OU lib incompleta no .exe
    escpos_printer = None

LARGURA = 42  # colunas do cupom


def _linha(char="-", largura=LARGURA):
    return char * largura


def _centralizar(texto, largura=LARGURA):
    return str(texto)[:largura].center(largura)


def _duas_colunas(esquerda, direita, largura=LARGURA):
    """Duas colunas: esquerda alinhada à esquerda, direita à direita."""
    esquerda = str(esquerda)
    direita = str(direita)
    espaco = largura - len(esquerda) - len(direita)
    if espaco < 1:
        esquerda = esquerda[: max(1, largura - len(direita) - 1)]
        espaco = largura - len(esquerda) - len(direita)
    return esquerda + " " * espaco + direita


def _fmt(valor):
    """Formata valor monetário em R$ (float com 2 casas)."""
    return f"R$ {float(valor):.2f}".replace(".", ",")


def _nome_item(item):
    return (
        item.get("name")
        or item.get("product_name")
        or item.get("produto")
        or f"Produto {item.get('product_id', '')}"
    ).strip()


def _data_hora(venda):
    for chave in ("created_at", "data", "data_hora"):
        if venda.get(chave):
            return str(venda[chave])
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def format_receipt(sale: dict, company: dict) -> str:
    """Formata o cupom de venda como texto de 42 colunas.

    ``sale``: dict da venda (ver ``services.create_sale``): ``id``, ``total``,
    ``change`` (troco), ``items`` (lista com qty, unit_price, total) e
    ``payments`` (lista com method, amount). ``company``: dict com ``name``,
    e opcionalmente ``tagline``, ``cnpj``, ``phone`` e ``address``.
    """
    empresa = company or {}
    linhas = []
    linhas.append(_centralizar(empresa.get("name", "Garcia Rações")))
    if empresa.get("tagline"):
        linhas.append(_centralizar(empresa["tagline"]))
    if empresa.get("address"):
        linhas.append(_centralizar(empresa["address"]))
    if empresa.get("phone"):
        linhas.append(_centralizar(f"Tel: {empresa['phone']}"))
    if empresa.get("cnpj"):
        linhas.append(_centralizar(f"CNPJ: {empresa['cnpj']}"))
    linhas.append(_linha("="))
    linhas.append(_duas_colunas(f"Cupom venda #{sale.get('id', '')}",
                                 _data_hora(sale)))
    linhas.append(_linha())
    linhas.append(_duas_colunas("ITEM", "VALOR"))
    for item in sale.get("items", []) or []:
        qty = item.get("qty", 0)
        unit_price = item.get("unit_price", 0)
        total_item = item.get("total", float(qty) * float(unit_price))
        nome = _nome_item(item)
        # Quantidade fracionada (granel) mostra 3 casas; inteira, sem casas.
        qtd_txt = f"{float(qty):.3f}".rstrip("0").rstrip(".")
        linhas.append(f"{qtd_txt} x {nome}"[:LARGURA])
        linhas.append(_duas_colunas(
            f"  @ {_fmt(unit_price)}", _fmt(total_item)))
    linhas.append(_linha())
    subtotal = sum(
        float(i.get("total", float(i.get("qty", 0)) * float(i.get("unit_price", 0))))
        for i in (sale.get("items", []) or [])
    )
    desconto = float(sale.get("discount", 0) or 0)
    if desconto:
        linhas.append(_duas_colunas("Subtotal", _fmt(subtotal)))
        linhas.append(_duas_colunas("Desconto", f"- {_fmt(desconto)}"))
    linhas.append(_duas_colunas("TOTAL", _fmt(sale.get("total", subtotal - desconto))))
    linhas.append(_linha())
    for pgto in sale.get("payments", []) or []:
        metodo = str(pgto.get("method", "")).capitalize()
        linhas.append(_duas_colunas(metodo, _fmt(pgto.get("amount", 0))))
    troco = float(sale.get("change", 0) or 0)
    if troco > 0:
        linhas.append(_duas_colunas("Troco", _fmt(troco)))
    ganhos = int(sale.get("loyalty_points_earned", 0) or 0)
    resgatados = int(sale.get("loyalty_points_redeemed", 0) or 0)
    if ganhos > 0:
        linhas.append(_duas_colunas("Pontos ganhos", str(ganhos)))
    if resgatados > 0:
        linhas.append(_duas_colunas("Pontos resgatados", str(resgatados)))
    linhas.append(_linha("="))
    linhas.append(_centralizar("Obrigado pela preferência!"))
    linhas.append(_centralizar("Volte sempre!"))
    linhas.append("")
    return "\n".join(linhas) + "\n"


def format_danfe_text(nfce: dict) -> str:
    """Formata o DANFE simplificado (texto) de uma NFC-e de demonstração.

    ``nfce``: dict com ``numero``, ``serie``, ``chave``, ``status``,
    ``emitente`` (dict), ``total`` e ``itens`` (opcional).
    """
    emitente = nfce.get("emitente", {}) or {}
    linhas = []
    linhas.append(_centralizar("DANFE SIMPLIFICADO - NFC-e"))
    linhas.append(_centralizar("DOCUMENTO SEM VALOR FISCAL — DEMONSTRAÇÃO"))
    linhas.append(_linha("="))
    linhas.append(_centralizar(emitente.get("nome", "Garcia Rações")))
    if emitente.get("cnpj"):
        linhas.append(_centralizar(f"CNPJ: {emitente['cnpj']}"))
    if emitente.get("endereco"):
        linhas.append(_centralizar(emitente["endereco"]))
    linhas.append(_linha())
    linhas.append(f"NFC-e nº {nfce.get('numero', '')}  Série {nfce.get('serie', '')}")
    linhas.append(f"Chave: {nfce.get('chave', '')}")
    linhas.append(f"Status: {nfce.get('status', 'demonstracao')}")
    if nfce.get("itens"):
        linhas.append(_linha())
        for item in nfce["itens"]:
            linhas.append(_duas_colunas(
                f"{item.get('qty', '')} x {_nome_item(item)}",
                _fmt(item.get("total", 0)),
            ))
    linhas.append(_linha())
    linhas.append(_duas_colunas("TOTAL", _fmt(nfce.get("total", 0))))
    linhas.append(_linha("="))
    linhas.append(_centralizar("DOCUMENTO SEM VALOR FISCAL — DEMONSTRAÇÃO"))
    linhas.append("")
    return "\n".join(linhas) + "\n"


class ReceiptPrinter:
    """Interface (ABC informal) de impressora de cupom."""

    def print_text(self, text: str) -> tuple[bool, str]:
        """Imprime ``text``. Retorna (sucesso, mensagem/caminho)."""
        raise NotImplementedError


def _pasta_cupons() -> Path:
    """Pasta 'cupons' ao lado do pacote zion (pasta do app)."""
    pasta = Path(__file__).resolve().parent.parent.parent / "cupons"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


class SystemPrinter(ReceiptPrinter):
    """Impressora do sistema: salva o cupom em .txt e imprime via SO.

    No Windows, tenta ``os.startfile(caminho, 'print')`` para abrir o
    diálogo de impressão. Em outros sistemas, apenas grava o arquivo.
    """

    def print_text(self, text: str) -> tuple[bool, str]:
        try:
            pasta = _pasta_cupons()
            nome = datetime.now().strftime("cupom_%Y%m%d_%H%M%S.txt")
            caminho = pasta / nome
            caminho.write_text(text, encoding="utf-8")
        except Exception as exc:
            return False, f"Não foi possível salvar o cupom: {exc}"
        if hasattr(os, "startfile"):
            try:
                os.startfile(str(caminho), "print")
            except Exception:
                pass  # arquivo já salvo; impressão pelo SO é melhor esforço
        return True, str(caminho)


class EscposPrinter(ReceiptPrinter):
    """Impressora térmica via python-escpos (USB ou rede).

    Sem python-escpos instalado, delega para ``SystemPrinter`` (grava .txt).
    """

    def __init__(self, vendor_id=None, product_id=None, host=None, port: int = 9100):
        self.vendor_id = vendor_id
        self.product_id = product_id
        self.host = host
        self.port = port
        self._fallback = SystemPrinter()

    def _conectar(self):
        """Cria a impressora escpos conforme a configuração. None se indisponível."""
        if escpos_printer is None:
            return None
        try:
            if self.host:
                return escpos_printer.Network(self.host, self.port)
            if self.vendor_id and self.product_id:
                return escpos_printer.Usb(
                    int(self.vendor_id, 0) if isinstance(self.vendor_id, str)
                    else self.vendor_id,
                    int(self.product_id, 0) if isinstance(self.product_id, str)
                    else self.product_id,
                )
        except Exception:
            return None
        return None

    def print_text(self, text: str) -> tuple[bool, str]:
        impressora = self._conectar()
        if impressora is None:
            return self._fallback.print_text(text)
        try:
            impressora.text(text)
            impressora.cut()
            impressora.close()
        except Exception as exc:
            return False, f"Falha ao imprimir na térmica: {exc}"
        return True, "Cupom enviado para a impressora térmica."


def get_printer(settings: dict) -> ReceiptPrinter:
    """Cria a impressora conforme as configurações.

    ``settings['printer']['type']``: 'sistema' -> SystemPrinter;
    'usb'/'rede' -> EscposPrinter (com fallback p/ SystemPrinter sem a lib).
    """
    cfg = (settings or {}).get("printer", {}) or {}
    tipo = str(cfg.get("type", "sistema")).lower()
    if tipo in ("usb", "rede"):
        return EscposPrinter(
            vendor_id=cfg.get("vendor_id"),
            product_id=cfg.get("product_id"),
            host=cfg.get("host") or None,
            port=int(cfg.get("port", 9100) or 9100),
        )
    return SystemPrinter()
