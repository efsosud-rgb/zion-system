"""Camada de banco de dados do Zion System (SQLite, somente stdlib).

Responsabilidades:
- caminho padrão do banco (``zion.db`` ao lado do aplicativo);
- conexão com ``row_factory = sqlite3.Row`` e chaves estrangeiras ligadas;
- criação idempotente de todas as tabelas;
- hash e verificação de PIN com PBKDF2-HMAC (salt aleatório por usuário,
  armazenado no formato ``salt_hex$hash_hex``).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# Nome do arquivo do banco de dados.
DB_FILENAME = "zion.db"

# Caminho padrão do banco (pasta do executável/app). A constante existe por
# compatibilidade; prefira chamar ``default_db_path()`` para obter o valor.
DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / DB_FILENAME


def default_db_path() -> Path:
    """Retorna o caminho padrão do banco: ``zion.db`` ao lado do app.

    Quando empacotado (PyInstaller e similares), usa a pasta do executável;
    em desenvolvimento, usa a raiz do projeto (pasta acima de ``zion/``).
    """
    base = Path(sys.executable).resolve()
    # Em execução empacotada, sys.executable é o .exe do app; em dev, é o
    # interpretador Python — nesse caso o banco fica na raiz do projeto.
    if getattr(sys, "frozen", False):
        return base.parent / DB_FILENAME
    return Path(__file__).resolve().parent.parent / DB_FILENAME


def get_connection(path=None) -> sqlite3.Connection:
    """Abre uma conexão SQLite com ``row_factory`` e FK ligadas.

    ``path`` pode ser um caminho (str/Path) ou ``None`` (usa o padrão).
    Passar ``":memory:"`` cria um banco em memória (útil para testes).
    """
    db_path = Path(path) if path is not None else default_db_path()
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def agora() -> str:
    """Data/hora atual no formato ISO ``YYYY-MM-DD HH:MM:SS``."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def hoje() -> str:
    """Data atual no formato ISO ``YYYY-MM-DD``."""
    return datetime.now().strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Criação das tabelas (idempotente)
# ---------------------------------------------------------------------------

_CREATE_TABLES = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        username TEXT NOT NULL UNIQUE,
        pin_hash TEXT NOT NULL,
        role TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        barcode TEXT UNIQUE,
        category TEXT,
        unit TEXT NOT NULL DEFAULT 'un' CHECK (unit IN ('kg', 'un', 'pct', 'g')),
        cost_price REAL NOT NULL DEFAULT 0,
        sale_price REAL NOT NULL DEFAULT 0,
        stock REAL NOT NULL DEFAULT 0,
        min_stock REAL NOT NULL DEFAULT 0,
        bulk INTEGER NOT NULL DEFAULT 0 CHECK (bulk IN (0, 1)),
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        cpf_cnpj TEXT,
        phone TEXT,
        address TEXT,
        credit_limit REAL NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sync_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entidade TEXT NOT NULL CHECK (entidade IN ('produto', 'cliente', 'venda', 'estoque')),
        local_id INTEGER NOT NULL,
        operacao TEXT NOT NULL CHECK (operacao IN ('criar', 'atualizar', 'excluir')),
        payload TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pendente'
            CHECK (status IN ('pendente', 'enviado', 'erro')),
        tentativas INTEGER NOT NULL DEFAULT 0,
        ultimo_erro TEXT,
        created_at TEXT NOT NULL,
        enviado_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sync_state (
        key TEXT PRIMARY KEY,
        value TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS suppliers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        cnpj TEXT,
        phone TEXT,
        email TEXT,
        active INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS stock_moves (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER NOT NULL REFERENCES products(id),
        type TEXT NOT NULL CHECK (type IN ('entrada', 'saida', 'ajuste', 'venda', 'devolucao')),
        qty REAL NOT NULL,
        reason TEXT,
        user_id INTEGER REFERENCES users(id),
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS cash_registers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER REFERENCES users(id),
        opened_at TEXT NOT NULL,
        closed_at TEXT,
        opening_amount REAL NOT NULL DEFAULT 0,
        counted_amount REAL,
        expected_amount REAL,
        difference REAL,
        status TEXT NOT NULL DEFAULT 'aberto' CHECK (status IN ('aberto', 'fechado'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sales (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        cash_register_id INTEGER REFERENCES cash_registers(id),
        user_id INTEGER REFERENCES users(id),
        customer_id INTEGER REFERENCES customers(id),
        total REAL NOT NULL DEFAULT 0,
        discount REAL NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'concluida' CHECK (status IN ('concluida', 'cancelada')),
        created_at TEXT NOT NULL,
        nfce_id INTEGER REFERENCES nfce_docs(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sale_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sale_id INTEGER NOT NULL REFERENCES sales(id),
        product_id INTEGER NOT NULL REFERENCES products(id),
        qty REAL NOT NULL,
        unit_price REAL NOT NULL,
        total REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sale_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sale_id INTEGER NOT NULL REFERENCES sales(id),
        method TEXT NOT NULL CHECK (method IN ('dinheiro', 'pix', 'debito', 'credito', 'fiado')),
        amount REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS finance_entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        type TEXT NOT NULL CHECK (type IN ('receita', 'despesa')),
        category TEXT,
        description TEXT,
        amount REAL NOT NULL,
        due_date TEXT,
        paid_date TEXT,
        cash_register_id INTEGER REFERENCES cash_registers(id),
        sale_id INTEGER REFERENCES sales(id),
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS nfce_docs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sale_id INTEGER REFERENCES sales(id),
        numero INTEGER,
        serie INTEGER,
        chave TEXT,
        status TEXT NOT NULL DEFAULT 'demonstracao'
            CHECK (status IN ('emitida', 'cancelada', 'inutilizada', 'demonstracao', 'erro')),
        xml_path TEXT,
        ambiente TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER REFERENCES users(id),
        action TEXT NOT NULL,
        detail TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS loyalty_moves (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        customer_id INTEGER NOT NULL REFERENCES customers(id),
        sale_id INTEGER REFERENCES sales(id),
        points INTEGER NOT NULL,
        reason TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS promotions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        product_id INTEGER REFERENCES products(id),
        category TEXT,
        discount_pct REAL NOT NULL CHECK (discount_pct > 0 AND discount_pct <= 100),
        start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    )
    """,
]


def init_db(conn: sqlite3.Connection) -> None:
    """Cria todas as tabelas (idempotente) e confirma a transação.

    Bancos criados antes da v1.4.0 ganham a coluna ``updated_at`` em
    ``products`` e ``customers`` por migração (``ALTER TABLE`` só quando a
    coluna ainda não existe) — ela é usada pela sincronização para decidir
    qual versão de um registro é a mais recente.
    """
    for sql in _CREATE_TABLES:
        conn.execute(sql)
    for tabela in ("products", "customers"):
        colunas = [linha[1] for linha in conn.execute(
            f"PRAGMA table_info({tabela})").fetchall()]
        if "updated_at" not in colunas:
            conn.execute(
                f"ALTER TABLE {tabela} ADD COLUMN updated_at TEXT")
    conn.commit()


# ---------------------------------------------------------------------------
# Hash de PIN
# ---------------------------------------------------------------------------

_ITERACOES_PBKDF2 = 100_000


def hash_pin(pin: str) -> str:
    """Gera o hash de um PIN com PBKDF2-HMAC-SHA256 e salt aleatório.

    Retorna ``salt_hex$hash_hex``. O salt é único por usuário/chamada.
    """
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", pin.encode("utf-8"), salt, _ITERACOES_PBKDF2
    )
    return f"{salt.hex()}${digest.hex()}"


def verify_pin(pin: str, pin_hash: str) -> bool:
    """Verifica um PIN contra um hash no formato ``salt_hex$hash_hex``.

    Retorna False para hashes em formato desconhecido (nunca levanta erro).
    """
    try:
        salt_hex, hash_hex = pin_hash.split("$", 1)
        salt = bytes.fromhex(salt_hex)
        esperado = bytes.fromhex(hash_hex)
    except (ValueError, AttributeError):
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256", pin.encode("utf-8"), salt, _ITERACOES_PBKDF2
    )
    return hmac.compare_digest(digest, esperado)
