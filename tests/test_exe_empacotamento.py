"""Testes de regressão do empacotamento do .exe (PyInstaller).

Bug da v1.4.0: ao abrir o ZionSystem.exe no Windows, o app morria com
``Failed to execute script 'main'`` porque ``from escpos import printer``
levantava ``FileNotFoundError`` (um arquivo de dados do python-escpos,
ex. ``capabilities.json``, não tinha sido empacotado) e o
``except ImportError`` de ``zion/hardware/printer.py`` não capturava
``OSError``. A impressora nunca pode matar o app: sem escpos (ou com o
escpos quebrado), o sistema cai para o ``SystemPrinter``.

O teste simula o .exe quebrado: um stub de ``escpos`` em ``sys.modules``
cujo acesso a qualquer atributo levanta ``FileNotFoundError``, e recarrega
``zion.hardware.printer`` por cima dele.
"""

import importlib
import sys
import types

import pytest

import zion.hardware.printer as printer_mod


class _EscposQuebrado(types.ModuleType):
    """Módulo 'escpos' que explode como o .exe sem capabilities.json."""

    def __getattr__(self, name):
        raise FileNotFoundError(
            "[Errno 2] No such file or directory: "
            "'...\\\\_MEI00003a1c2\\\\escpos\\\\capabilities.json'"
        )


@pytest.fixture
def modulo_com_escpos_quebrado():
    """Recarrega zion.hardware.printer com um escpos quebrado.

    Restaura os módulos originais ao final, para não contaminar os
    outros testes.
    """
    nomes = ("escpos", "escpos.printer", "zion.hardware.printer")
    guardados = {nome: sys.modules.get(nome) for nome in nomes}
    sys.modules["escpos"] = _EscposQuebrado("escpos")
    sys.modules.pop("escpos.printer", None)
    sys.modules.pop("zion.hardware.printer", None)
    importlib.import_module("zion.hardware.printer")
    quebrado = sys.modules["zion.hardware.printer"]
    try:
        yield quebrado
    finally:
        sys.modules.pop("zion.hardware.printer", None)
        sys.modules.pop("escpos", None)
        for nome, mod in guardados.items():
            if mod is not None:
                sys.modules[nome] = mod
            else:
                sys.modules.pop(nome, None)
        importlib.import_module("zion.hardware.printer")


def test_filenotfounderror_no_escpos_nao_mata_o_modulo(modulo_com_escpos_quebrado):
    """O import do escpos quebrado vira escpos_printer=None, sem exceção."""
    assert modulo_com_escpos_quebrado.escpos_printer is None


def test_impressora_termica_com_escpos_quebrado_cai_para_sistema(
    modulo_com_escpos_quebrado, tmp_path, monkeypatch
):
    """Com escpos quebrado, a térmica USB delega ao SystemPrinter e imprime."""
    monkeypatch.setattr(
        modulo_com_escpos_quebrado, "_pasta_cupons", lambda: tmp_path
    )
    impressora = modulo_com_escpos_quebrado.get_printer(
        {"printer": {"type": "usb", "vendor_id": "0x04b8", "product_id": "0x0202"}}
    )
    assert isinstance(impressora, modulo_com_escpos_quebrado.EscposPrinter)
    assert impressora._conectar() is None  # sem escpos, não há térmica
    ok, mensagem = impressora.print_text("CUPOM TESTE\n")
    assert ok is True
    arquivos = list(tmp_path.glob("cupom_*.txt"))
    assert len(arquivos) == 1
    assert "CUPOM TESTE" in arquivos[0].read_text(encoding="utf-8")


def test_formatar_cupom_funciona_com_escpos_quebrado(modulo_com_escpos_quebrado):
    """Formatar o cupom não depende do escpos."""
    venda = {
        "id": 1,
        "total": 29.90,
        "items": [
            {"name": "Ração Cão Adulto 10kg", "qty": 1, "unit_price": 29.90}
        ],
        "payments": [{"method": "dinheiro", "amount": 29.90}],
    }
    texto = modulo_com_escpos_quebrado.format_receipt(venda, {"name": "Garcia Rações"})
    assert "Ração Cão Adulto 10kg" in texto
    assert "R$ 29,90" in texto


@pytest.mark.skipif(
    importlib.util.find_spec("escpos") is None,
    reason="python-escpos não instalado neste ambiente (no CI ele está)",
)
def test_escpos_saudavel_carrega_normalmente():
    """Com o escpos instalado e íntegro, o módulo usa a lib de verdade."""
    assert printer_mod.escpos_printer is not None
