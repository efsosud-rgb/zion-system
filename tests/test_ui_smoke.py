"""Testes de fumaça da UI do Zion System (pytest).

Sem abrir janela real, exceto o teste de smoke, que roda
``python3 main.py --smoke`` sob xvfb-run e verifica saída 0.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent

MODULOS_UI = [
    "zion.ui",
    "zion.ui.widgets",
    "zion.ui.login",
    "zion.ui.app",
    "zion.ui.dashboard",
    "zion.ui.pdv",
    "zion.ui.cadastros",
    "zion.ui.estoque",
    "zion.ui.importacao",
    "zion.ui.financeiro",
    "zion.ui.fidelidade",
    "zion.ui.caixa",
    "zion.ui.nfce",
    "zion.ui.observabilidade",
    "zion.ui.sincronizacao",
    "zion.sync",
    "zion.ui.configuracoes",
]


@pytest.mark.parametrize("modulo", MODULOS_UI)
def test_imports_ui(modulo):
    """Todos os módulos da UI importam sem erro (sem abrir janela)."""
    __import__(modulo)


def test_brl_formata_certo():
    from zion.ui.widgets import brl

    assert brl(0) == "R$ 0,00"
    assert brl(1.5) == "R$ 1,50"
    assert brl(1234.56) == "R$ 1.234,56"
    assert brl(1234567.89) == "R$ 1.234.567,89"
    assert brl(10) == "R$ 10,00"


def test_parse_brl():
    from zion.ui.widgets import parse_brl

    assert parse_brl("1.234,56") == 1234.56
    assert parse_brl("1234,56") == 1234.56
    assert parse_brl("1234.56") == 1234.56
    assert parse_brl("R$ 100,00") == 100.00
    assert parse_brl("0") == 0.0
    with pytest.raises(ValueError):
        parse_brl("abc")
    with pytest.raises(ValueError):
        parse_brl("")


def test_main_help():
    """``python3 main.py --help`` sai com código 0."""
    resultado = subprocess.run(
        [sys.executable, "main.py", "--help"],
        cwd=RAIZ, capture_output=True, text=True, timeout=30)
    assert resultado.returncode == 0
    assert "--smoke" in resultado.stdout
    assert "--db" in resultado.stdout


def test_smoke_xvfb():
    """Roda ``main.py --smoke`` sob xvfb-run e verifica saída 0."""
    if shutil.which("xvfb-run") is None:
        pytest.skip("xvfb-run não disponível nesta máquina")
    resultado = subprocess.run(
        ["xvfb-run", "-a", sys.executable, "main.py", "--smoke",
         "--db", ":memory:"],
        cwd=RAIZ, capture_output=True, text=True, timeout=90)
    assert resultado.returncode == 0, (
        f"smoke falhou (rc={resultado.returncode}):\n"
        f"stdout: {resultado.stdout}\nstderr: {resultado.stderr}")
    assert "SMOKE OK" in resultado.stdout
