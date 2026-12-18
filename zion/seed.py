"""Dados de demonstração do Zion System (Garcia Rações).

``seed_demo_data`` é idempotente: só popula quando a tabela ``products``
está vazia. Não abre caixa — o app abre na tela de login e o caixa pede
abertura. Marca ``seed.demo=1`` em settings.
"""

from __future__ import annotations

import sqlite3

from .db import agora, hash_pin

_USUARIOS = [
    # (name, username, pin, role)
    ("Administrador", "admin", "1234", "administrador"),
    ("Gerente", "gerente", "2345", "gerente"),
    ("Caixa", "caixa", "3456", "caixa"),
    ("Estoquista", "estoquista", "4567", "estoque"),
]

# (name, barcode, category, unit, cost_price, sale_price, stock, min_stock, bulk)
_PRODUTOS = [
    ("Ração Cão Adulto Carne 15kg", "7891000000011", "Ração Cães", "pct", 98.00, 139.90, 25, 5, 0),
    ("Ração Cão Filhote Frango 10kg", "7891000000028", "Ração Cães", "pct", 76.50, 109.90, 18, 5, 0),
    ("Ração Gato Adulto Salmão 7,5kg", "7891000000035", "Ração Gatos", "pct", 64.00, 94.90, 20, 5, 0),
    ("Ração Gato Filhote 3kg", "7891000000042", "Ração Gatos", "pct", 32.00, 49.90, 15, 5, 0),
    ("Sachê Cão Carne 100g", "7891000000059", "Sachês", "un", 1.80, 3.49, 120, 30, 0),
    ("Sachê Gato Frango 85g", "7891000000066", "Sachês", "un", 1.60, 3.29, 140, 30, 0),
    ("Petisco Biscoito Ossinho 500g", "7891000000073", "Petiscos", "pct", 6.50, 12.90, 40, 10, 0),
    ("Areia Higiênica Gatos 4kg", "7891000000080", "Higiene", "pct", 9.90, 18.90, 35, 10, 0),
    ("Shampoo Neutro Pet 500ml", "7891000000097", "Higiene", "un", 11.00, 21.90, 28, 8, 0),
    ("Brinquedo Bola Corda", "7891000000103", "Brinquedos", "un", 7.50, 15.90, 22, 5, 0),
    # Rações a granel (venda por kg, quantidade fracionada permitida).
    ("Ração Cão Adulto Granel", "7891000000110", "Ração a Granel", "kg", 7.20, 11.90, 120.0, 20.0, 1),
    ("Ração Cão Filhote Granel", "7891000000127", "Ração a Granel", "kg", 8.40, 13.90, 80.0, 20.0, 1),
    ("Ração Gato Adulto Granel", "7891000000134", "Ração a Granel", "kg", 9.00, 14.90, 90.0, 20.0, 1),
    ("Ração Gato Castrado Granel", "7891000000141", "Ração a Granel", "kg", 10.50, 17.90, 60.0, 15.0, 1),
    ("Ração Cão Raças Pequenas Granel", "7891000000158", "Ração a Granel", "kg", 8.90, 14.90, 70.0, 15.0, 1),
]

_CLIENTES = [
    # (name, cpf_cnpj, phone, address, credit_limit)
    ("Maria da Silva", "123.456.789-00", "(21) 98888-1111", "Rua das Flores, 123 - Itaguaí/RJ", 500.00),
    ("João Pereira", "987.654.321-00", "(21) 97777-2222", "Av. Central, 456 - Itaguaí/RJ", 200.00),
    ("Ana Souza", "456.789.123-00", "(21) 96666-3333", "Rua do Comércio, 789 - Itaguaí/RJ", 0.00),
]

_FORNECEDORES = [
    # (name, cnpj, phone, email)
    ("PetFood Distribuidora Ltda", "12.345.678/0001-90", "(21) 3333-4444", "vendas@petfood.com.br"),
    ("AgroPet Atacado S.A.", "98.765.432/0001-10", "(21) 2222-5555", "pedidos@agropet.com.br"),
]


def seed_demo_data(conn: sqlite3.Connection) -> dict:
    """Popula o banco com dados de demonstração (idempotente).

    Retorna dict com ``seeded`` (bool) e as quantidades criadas.
    Se já houver produtos, não faz nada e retorna ``seeded=False``.
    """
    existentes = conn.execute("SELECT COUNT(*) AS n FROM products").fetchone()["n"]
    if existentes > 0:
        return {"seeded": False, "users": 0, "products": 0,
                "customers": 0, "suppliers": 0}

    conn.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
        ("company.name", "Garcia Rações"),
    )
    conn.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
        ("company.tagline", "Gestão inteligente para pet shops"),
    )
    conn.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
        ("seed.demo", "1"),
    )

    for name, username, pin, role in _USUARIOS:
        conn.execute(
            "INSERT OR IGNORE INTO users (name, username, pin_hash, role,"
            " active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
            (name, username, hash_pin(pin), role, agora()),
        )

    for nome, barcode, categoria, unidade, custo, venda, estoque, minimo, bulk in _PRODUTOS:
        conn.execute(
            "INSERT OR IGNORE INTO products (name, barcode, category, unit,"
            " cost_price, sale_price, stock, min_stock, bulk, active,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (nome, barcode, categoria, unidade, custo, venda,
             estoque, minimo, bulk, agora()),
        )

    for nome, cpf, telefone, endereco, limite in _CLIENTES:
        conn.execute(
            "INSERT INTO customers (name, cpf_cnpj, phone, address,"
            " credit_limit, active, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
            (nome, cpf, telefone, endereco, limite, agora()),
        )

    for nome, cnpj, telefone, email in _FORNECEDORES:
        conn.execute(
            "INSERT INTO suppliers (name, cnpj, phone, email, active)"
            " VALUES (?, ?, ?, ?, 1)",
            (nome, cnpj, telefone, email),
        )

    conn.commit()
    return {
        "seeded": True,
        "users": len(_USUARIOS),
        "products": len(_PRODUTOS),
        "customers": len(_CLIENTES),
        "suppliers": len(_FORNECEDORES),
    }
