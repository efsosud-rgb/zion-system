"""Observabilidade local do Zion System (somente stdlib, sem rede).

Registra cada operação importante (venda, caixa, estoque, importação,
NFC-e, cadastros) em dois lugares:

1. **Memória** — os últimos 500 eventos ficam em ``_EVENTOS`` e os
   agregados por operação em ``_AGREGADOS``. Funciona sempre, inclusive
   em testes com banco em memória, e alimenta a tela "Logs e métricas".
2. **Arquivo** — quando configurado (o ``main.py`` aponta para a pasta
   ``logs/`` ao lado do ``zion.db``), os eventos também vão para
   ``logs/zion.log`` em formato JSON Lines (uma linha por evento),
   com rotação automática (1 MB por arquivo, até 5 arquivos antigos).

Um evento tem: ``ts`` (ISO), ``operacao``, ``usuario``, ``duracao_ms``,
``status`` (``ok`` ou ``erro``), ``erro`` (mensagem, quando houver) e
``detalhe``. Nada é enviado para fora do PC da loja (LGPD: dados locais).

Uso:
    observability.configure(db_path="C:/ZionSystem/zion.db")
    with observability.medir("venda.criar", usuario=user):
        ...  # a operação; erro é registrado e relançado
    observability.resumo_metricas(conn, dias=7)
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

# Nome do arquivo de log e limites de rotação / memória.
LOG_FILENAME = "zion.log"
_MAX_BYTES_ARQUIVO = 1_000_000
_BACKUPS_ARQUIVO = 5
_MAX_EVENTOS_MEMORIA = 500

_LOGGER_NAME = "zion"

_lock = threading.Lock()
_LOG_DIR: Path | None = None
_EVENTOS: deque = deque(maxlen=_MAX_EVENTOS_MEMORIA)
_AGREGADOS: dict[str, dict] = {}


# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------

def default_log_dir(db_path=None) -> Path | None:
    """Pasta de logs padrão: ``logs/`` ao lado do banco.

    ``db_path`` pode ser um caminho ou ``":memory:"`` (sem arquivo de log).
    Sem ``db_path``, usa a pasta do banco padrão (``zion.db`` ao lado do app).
    """
    if db_path is not None and str(db_path) == ":memory:":
        return None
    if db_path is not None:
        return Path(db_path).parent / "logs"
    from .db import default_db_path

    return default_db_path().parent / "logs"


def configure(log_dir=None, db_path=None) -> Path | None:
    """Ativa o log em arquivo na pasta informada (ou ao lado do banco).

    Cria a pasta se necessário. Chamar de novo troca a pasta (o handler
    antigo é fechado). Devolve o caminho da pasta ou None (só memória).
    Nunca levanta erro: se a pasta não puder ser criada, o log em arquivo
    fica desligado e o log em memória continua funcionando.
    """
    global _LOG_DIR
    pasta = Path(log_dir) if log_dir is not None else default_log_dir(db_path)
    _LOG_DIR = pasta
    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass
    if pasta is None:
        return None
    try:
        pasta.mkdir(parents=True, exist_ok=True)
        from logging.handlers import RotatingFileHandler

        handler = RotatingFileHandler(
            pasta / LOG_FILENAME, maxBytes=_MAX_BYTES_ARQUIVO,
            backupCount=_BACKUPS_ARQUIVO, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    except (OSError, ValueError):
        _LOG_DIR = None
        return None
    return pasta


def reset() -> None:
    """Limpa eventos/agregados em memória e desliga o log em arquivo.

    Uso em testes, para isolar uma suíte da outra.
    """
    global _LOG_DIR
    with _lock:
        _EVENTOS.clear()
        _AGREGADOS.clear()
    logger = logging.getLogger(_LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass
    _LOG_DIR = None


def get_log_dir() -> Path | None:
    """Pasta atual do log em arquivo (ou None, se só memória)."""
    return _LOG_DIR


def get_log_path() -> Path | None:
    """Caminho do arquivo ``zion.log`` (ou None, se só memória)."""
    return _LOG_DIR / LOG_FILENAME if _LOG_DIR is not None else None


# ---------------------------------------------------------------------------
# Registro de eventos
# ---------------------------------------------------------------------------

def _nome_usuario(usuario) -> str:
    """Extrai um nome legível do usuário (dict, str ou None)."""
    if usuario is None:
        return "sistema"
    if isinstance(usuario, str):
        return usuario or "sistema"
    if isinstance(usuario, dict):
        return (
            usuario.get("name") or usuario.get("username") or "sistema"
        )
    return str(usuario)


def registrar_operacao(operacao: str, usuario=None, duracao_ms=None,
                       status: str = "ok", erro: str | None = None,
                       detalhe: str = "") -> dict:
    """Registra um evento de operação (memória + arquivo, se configurado).

    ``status`` é ``"ok"`` ou ``"erro"``; ``erro`` traz a mensagem quando
    houver. Nunca levanta erro — falhar o log não pode quebrar a venda.
    Devolve o dict do evento registrado.
    """
    from datetime import datetime

    evento = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "operacao": str(operacao),
        "usuario": _nome_usuario(usuario),
        "duracao_ms": (round(float(duracao_ms), 1)
                       if duracao_ms is not None else None),
        "status": "erro" if erro else status,
        "erro": str(erro) if erro else "",
        "detalhe": str(detalhe or ""),
    }
    with _lock:
        _EVENTOS.append(evento)
        agregado = _AGREGADOS.setdefault(
            evento["operacao"], {"total": 0, "erros": 0, "duracao_ms": 0.0,
                                 "com_duracao": 0})
        agregado["total"] += 1
        if evento["status"] == "erro":
            agregado["erros"] += 1
        if evento["duracao_ms"] is not None:
            agregado["duracao_ms"] += evento["duracao_ms"]
            agregado["com_duracao"] += 1
    if _LOG_DIR is not None:
        try:
            nivel = logging.ERROR if evento["status"] == "erro" else logging.INFO
            logging.getLogger(_LOGGER_NAME).log(
                nivel, json.dumps(evento, ensure_ascii=False))
            for handler in logging.getLogger(_LOGGER_NAME).handlers:
                handler.flush()
        except Exception:
            pass  # log em arquivo é acessório; nunca quebra a operação
    return evento


@contextmanager
def medir(operacao: str, usuario=None, detalhe: str = ""):
    """Mede uma operação e registra o resultado (ok ou erro).

    Uso: ``with medir("venda.criar", usuario=user): ...``. Se o bloco
    levantar exceção, o erro é registrado e a exceção é relançada.
    """
    inicio = time.perf_counter()
    try:
        yield
    except Exception as exc:
        registrar_operacao(
            operacao, usuario=usuario,
            duracao_ms=(time.perf_counter() - inicio) * 1000,
            status="erro", erro=str(exc), detalhe=detalhe)
        raise
    registrar_operacao(
        operacao, usuario=usuario,
        duracao_ms=(time.perf_counter() - inicio) * 1000,
        status="ok", detalhe=detalhe)


def observado(operacao: str):
    """Decorador para funções de ``services.py``.

    Mede a chamada e registra ok/erro. O usuário é o 2º argumento
    posicional (``conn, user, ...``) ou a kwarg ``user``. Não muda a
    assinatura nem o comportamento da função decorada.
    """
    def _decorador(funcao):
        import functools

        @functools.wraps(funcao)
        def _envolvida(*args, **kwargs):
            usuario = None
            if len(args) > 1:
                usuario = args[1]
            elif "user" in kwargs:
                usuario = kwargs["user"]
            with medir(operacao, usuario=usuario):
                return funcao(*args, **kwargs)

        return _envolvida

    return _decorador


# ---------------------------------------------------------------------------
# Leitura de eventos
# ---------------------------------------------------------------------------

def _eventos_do_arquivo(limite: int = 200) -> list[dict]:
    """Lê os últimos eventos do arquivo ``zion.log`` (JSON Lines)."""
    caminho = get_log_path()
    if caminho is None or not caminho.exists():
        return []
    try:
        linhas = caminho.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    eventos = []
    for linha in reversed(linhas):
        linha = linha.strip()
        if not linha:
            continue
        try:
            eventos.append(json.loads(linha))
        except ValueError:
            continue
        if len(eventos) >= limite:
            break
    return eventos


def ler_eventos(limite: int = 200, somente_erros: bool = False) -> list[dict]:
    """Últimos eventos, do mais recente ao mais antigo.

    Prefere os eventos em memória (da sessão atual); se a memória estiver
    vazia, lê do arquivo de log. Com ``somente_erros=True``, só erros.
    """
    with _lock:
        eventos = list(reversed(_EVENTOS))
    if not eventos:
        eventos = _eventos_do_arquivo(limite)
    if somente_erros:
        eventos = [e for e in eventos if e.get("status") == "erro"]
    return eventos[:limite]


def ultimos_erros(limite: int = 20) -> list[dict]:
    """Últimos eventos com erro (mais recente primeiro)."""
    return ler_eventos(limite=limite, somente_erros=True)


def tempo_medio_ms(operacao: str | None = None) -> float | None:
    """Tempo médio (ms) de uma operação — ou de todas, se ``operacao`` é None.

    Devolve None quando não há nenhuma medição registrada.
    """
    with _lock:
        if operacao is not None:
            agregado = _AGREGADOS.get(operacao)
            if not agregado or not agregado["com_duracao"]:
                return None
            return round(agregado["duracao_ms"] / agregado["com_duracao"], 1)
        total_duracao = sum(a["duracao_ms"] for a in _AGREGADOS.values())
        total_medidas = sum(a["com_duracao"] for a in _AGREGADOS.values())
    if not total_medidas:
        return None
    return round(total_duracao / total_medidas, 1)


def erros_por_operacao() -> dict[str, int]:
    """Quantidade de erros por operação (só operações com erro)."""
    with _lock:
        return {op: a["erros"] for op, a in _AGREGADOS.items()
                if a["erros"] > 0}


# ---------------------------------------------------------------------------
# Métricas (banco + eventos)
# ---------------------------------------------------------------------------

def vendas_por_dia(conn, dias: int = 7) -> list[dict]:
    """Vendas concluídas por dia nos últimos ``dias`` dias.

    Lista de dicts ``{"data": "YYYY-MM-DD", "qtd": n, "total": R$}``,
    do dia mais antigo ao mais recente (inclui dias sem venda, com zero).
    """
    fim = date.today()
    inicio = fim - timedelta(days=max(int(dias) - 1, 0))
    linhas = conn.execute(
        "SELECT substr(created_at, 1, 10) AS data, COUNT(*) AS qtd,"
        " COALESCE(SUM(total), 0) AS total FROM sales"
        " WHERE status = 'concluida' AND substr(created_at, 1, 10)"
        " BETWEEN ? AND ? GROUP BY data",
        (inicio.isoformat(), fim.isoformat()),
    ).fetchall()
    por_data = {l["data"]: {"qtd": int(l["qtd"]),
                            "total": round(float(l["total"]), 2)}
                for l in linhas}
    resultado = []
    dia = inicio
    while dia <= fim:
        chave = dia.isoformat()
        resultado.append({"data": chave,
                          "qtd": por_data.get(chave, {}).get("qtd", 0),
                          "total": por_data.get(chave, {}).get("total", 0.0)})
        dia += timedelta(days=1)
    return resultado


def resumo_metricas(conn, dias: int = 7) -> dict:
    """Resumo de métricas locais (banco + eventos registrados).

    Chaves: ``vendas_hoje`` (qtd/total), ``ticket_medio_hoje``,
    ``vendas_periodo`` (qtd/total nos últimos ``dias`` dias),
    ``tempo_medio_pdv_ms`` (média de ``venda.criar``; None sem medições),
    ``tempo_medio_ms`` (média de todas as operações medidas),
    ``total_operacoes``, ``total_erros``, ``taxa_erro_pct``,
    ``erros_por_operacao``, ``estoque_baixo`` (qtd de produtos),
    ``caixa_aberto`` (bool) e ``vendas_por_dia``.
    """
    from .services import (get_low_stock, get_open_cash_register,
                           sales_report)
    from .db import hoje

    hoje_str = hoje()
    inicio = (date.today() - timedelta(days=max(int(dias) - 1, 0))).isoformat()
    rel_hoje = sales_report(conn, hoje_str, hoje_str)
    rel_periodo = sales_report(conn, inicio, hoje_str)
    with _lock:
        total_operacoes = sum(a["total"] for a in _AGREGADOS.values())
        total_erros = sum(a["erros"] for a in _AGREGADOS.values())
        erros = {op: a["erros"] for op, a in _AGREGADOS.items()
                 if a["erros"] > 0}
    taxa_erro = (round(total_erros / total_operacoes * 100, 1)
                 if total_operacoes else 0.0)
    return {
        "vendas_hoje": {"qtd": rel_hoje["qtd_vendas"],
                        "total": rel_hoje["total_vendas"]},
        "ticket_medio_hoje": rel_hoje["ticket_medio"],
        "vendas_periodo": {"qtd": rel_periodo["qtd_vendas"],
                           "total": rel_periodo["total_vendas"]},
        "tempo_medio_pdv_ms": tempo_medio_ms("venda.criar"),
        "tempo_medio_ms": tempo_medio_ms(),
        "total_operacoes": total_operacoes,
        "total_erros": total_erros,
        "taxa_erro_pct": taxa_erro,
        "erros_por_operacao": erros,
        "estoque_baixo": len(get_low_stock(conn)),
        "caixa_aberto": get_open_cash_register(conn) is not None,
        "vendas_por_dia": vendas_por_dia(conn, dias=dias),
    }


# Pasta de logs via variável de ambiente (útil em testes e suporte):
# ZION_LOG_DIR=/caminho/para/logs — configure() lê na importação? Não:
# a pasta só é aplicada por configure(); a variável é lida por main.py.
# (Mantido aqui documentado para não haver efeito colateral de importação.)
def pasta_por_ambiente() -> Path | None:
    """Pasta de logs da variável de ambiente ``ZION_LOG_DIR`` (ou None)."""
    valor = os.environ.get("ZION_LOG_DIR")
    return Path(valor) if valor else None
