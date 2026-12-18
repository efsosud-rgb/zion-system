"""Configurações do Zion System (Garcia Rações).

As configurações ficam persistidas na tabela ``settings(key PRIMARY KEY, value)``
do banco SQLite (criada pelo módulo ``zion.db`` — Child 1). Este módulo NÃO
importa ``db.py``: ele recebe uma conexão ``sqlite3`` pronta como argumento.

As chaves são pontilhadas (ex.: ``"scale.port"``, ``"nfce.serie"``) e os valores
são gravados como JSON, para preservar tipos (bool, int, float, dict).
``load_settings`` mescla o que está no banco sobre ``DEFAULTS``.
"""

import copy
import json

# ---------------------------------------------------------------------------
# Padrões
# ---------------------------------------------------------------------------

DEFAULTS = {
    "scale": {
        "enabled": True,
        "port": "COM3",
        "baud": 9600,
        "mode": "simulada",  # 'simulada' | 'serial'
    },
    "printer": {
        "enabled": True,
        "type": "sistema",  # 'usb' | 'rede' | 'sistema'
        "vendor_id": None,
        "product_id": None,
        "host": "",
        "port": 9100,
    },
    "tef": {
        "provider": "mock",  # 'mock' | 'clisitef' | 'paygo' | 'manual'
    },
    "nfce": {
        "ambiente": "homologacao",  # 'homologacao' | 'producao'
        "serie": 1,
        "numero_proximo": 1,
        "emitente": {
            "cnpj": "",
            "nome": "Garcia Rações",
            "ie": "",
            "uf": "RJ",
            "endereco": "",
        },
        "certificado_path": "",
        "contingencia": False,
    },
    "company": {
        "name": "Garcia Rações",
        "tagline": "Gestão inteligente para pet shops",
        "cnpj": "",
        "phone": "",
        "address": "",
    },
    "backup": {
        "auto": True,
        "pasta": "backups",
    },
    "sync": {
        # Sincronização com o app mobile (Supabase + Cloudflare Worker).
        # Desligada por padrão: sem configuração, o sistema segue 100%
        # local/offline. A chave é a chave ANON (pública) do Supabase —
        # NUNCA cole aqui a service_role key (ela ignora as regras de
        # acesso e não pode ficar num aplicativo instalado na loja).
        "enabled": False,
        "supabase_url": "",
        "supabase_key": "",
        # URL do Worker Cloudflare (ex.: https://zion-sync.seu-dominio.workers.dev).
        # Quando preenchida, as chamadas vão pelo Worker (que injeta a
        # chave do Supabase) em vez de irem direto ao Supabase.
        "cloudflare_worker_url": "",
        "intervalo_minutos": 15,
    },
    "loyalty": {
        # Fidelidade: 1 ponto a cada R$ 10,00 em compras; 100 pontos valem
        # R$ 5,00 de desconto na próxima venda. Desligar zera o acúmulo e
        # o resgate (o saldo já acumulado é mantido).
        "enabled": True,
        "reais_por_ponto": 10.0,
        "pontos_por_faixa": 1,
        "pontos_para_resgate": 100,
        "valor_resgate": 5.0,
    },
}


# ---------------------------------------------------------------------------
# Utilidades internas
# ---------------------------------------------------------------------------

def _achatar(dicionario, prefixo=""):
    """Achata um dict aninhado em chaves pontilhadas: {'a': {'b': 1}} -> {'a.b': 1}."""
    itens = {}
    for chave, valor in dicionario.items():
        caminho = f"{prefixo}.{chave}" if prefixo else str(chave)
        if isinstance(valor, dict):
            itens.update(_achatar(valor, caminho))
        else:
            itens[caminho] = valor
    return itens


def _desachatar(itens):
    """Reverte _achatar: {'a.b': 1} -> {'a': {'b': 1}}."""
    resultado = {}
    for caminho, valor in itens.items():
        partes = str(caminho).split(".")
        alvo = resultado
        for parte in partes[:-1]:
            alvo = alvo.setdefault(parte, {})
        alvo[partes[-1]] = valor
    return resultado


def _mesclar(base, sobreposicao):
    """Mescla ``sobreposicao`` sobre ``base`` (recursivo para dicts)."""
    resultado = copy.deepcopy(base)
    for chave, valor in sobreposicao.items():
        if (
            chave in resultado
            and isinstance(resultado[chave], dict)
            and isinstance(valor, dict)
        ):
            resultado[chave] = _mesclar(resultado[chave], valor)
        else:
            resultado[chave] = copy.deepcopy(valor)
    return resultado


def _decodificar(valor_bruto):
    """Decodifica um valor lido da tabela settings (JSON, com fallback p/ texto)."""
    if valor_bruto is None:
        return None
    try:
        return json.loads(valor_bruto)
    except (ValueError, TypeError):
        return valor_bruto


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------

def load_settings(conn) -> dict:
    """Lê a tabela settings e devolve as configurações mescladas sobre DEFAULTS.

    Se a tabela estiver vazia (ou não existir), devolve uma cópia de DEFAULTS.
    """
    configuracoes = copy.deepcopy(DEFAULTS)
    try:
        linhas = conn.execute("SELECT key, value FROM settings").fetchall()
    except Exception:
        return configuracoes
    armazenadas = {}
    for linha in linhas:
        chave = linha["key"] if hasattr(linha, "__getitem__") else linha[0]
        valor = linha["value"] if hasattr(linha, "__getitem__") else linha[1]
        armazenadas[chave] = _decodificar(valor)
    return _mesclar(configuracoes, _desachatar(armazenadas))


def save_settings(conn, settings: dict) -> None:
    """Grava ``settings`` (dict aninhado) na tabela settings (upsert por chave)."""
    for chave, valor in _achatar(settings).items():
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (chave, json.dumps(valor, ensure_ascii=False)),
        )
    conn.commit()


def get_setting(conn, key, default=None):
    """Lê uma configuração pela chave pontilhada (ex.: ``'scale.port'``).

    Procura primeiro no banco; se não existir, procura em DEFAULTS; se não
    existir em nenhum dos dois, devolve ``default``.
    """
    try:
        linha = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
    except Exception:
        linha = None
    if linha is not None:
        valor = linha["value"] if hasattr(linha, "__getitem__") else linha[0]
        return _decodificar(valor)
    partes = str(key).split(".")
    alvo = DEFAULTS
    for parte in partes:
        if isinstance(alvo, dict) and parte in alvo:
            alvo = alvo[parte]
        else:
            return default
    return copy.deepcopy(alvo)


def set_setting(conn, key, value) -> None:
    """Grava uma única configuração (chave pontilhada) na tabela settings."""
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )
    conn.commit()
