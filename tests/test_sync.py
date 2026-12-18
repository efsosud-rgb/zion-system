"""Testes da sincronização do Zion System (pytest, sem rede, sem Tkinter).

Cobre: fila local (enfileirar/deduplicar/marcar enviado/erro), payloads,
provedor mock (push/pull), sincronização completa, conflito de vendas
(append-only) e de produtos/clientes (última escrita vence), modo
desligado/sem configuração, migração da coluna updated_at e os ganchos
de enfileiramento em vendas/produtos/clientes/estoque.
"""

from __future__ import annotations

import pytest

from zion import config as config_mod
from zion import sync
from zion.db import get_connection, init_db
from zion.seed import seed_demo_data
from zion.services import (
    adjust_stock,
    authenticate,
    cancel_sale,
    create_customer,
    create_product,
    create_sale,
    open_cash_register,
    update_customer,
    update_product,
)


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


def admin(conexao):
    user = authenticate(conexao, "admin", "1234")
    assert user is not None
    return user


def abrir_caixa(conexao, user, valor=100.0):
    return open_cash_register(conexao, user, valor)


def produto_por_nome(conexao, nome):
    return dict(conexao.execute(
        "SELECT * FROM products WHERE name = ?", (nome,)).fetchone())


def vender(conexao, user, nome_produto="Ração Cão Adulto Granel", qtd=1.0,
           preco=None):
    produto = produto_por_nome(conexao, nome_produto)
    item = {"product_id": produto["id"], "qty": qtd}
    if preco is not None:
        item["unit_price"] = preco
    return create_sale(
        conexao, user, [item],
        [{"method": "dinheiro", "amount": 1000.0}])


# ---------------------------------------------------------------------------
# Configuração e migração
# ---------------------------------------------------------------------------

def test_config_sync_padrao_desligada(conn):
    cfg = config_mod.load_settings(conn)["sync"]
    assert cfg["enabled"] is False
    assert cfg["supabase_url"] == ""
    assert cfg["supabase_key"] == ""
    assert cfg["cloudflare_worker_url"] == ""
    assert cfg["intervalo_minutos"] == 15


def test_sem_provedor_quando_desligado_ou_sem_config(conn):
    assert sync.get_sync_provider({"sync": {"enabled": False}}) is None
    assert sync.get_sync_provider({"sync": {
        "enabled": True, "supabase_url": "", "supabase_key": ""}}) is None
    assert sync.get_sync_provider({}) is None


def test_provedor_cloudflare_quando_worker_configurado():
    provedor = sync.get_sync_provider({"sync": {
        "enabled": True,
        "cloudflare_worker_url": "https://zion-sync.exemplo.workers.dev",
        "supabase_url": "https://xyz.supabase.co",
        "supabase_key": "chave-que-nao-deve-ser-enviada"}})
    assert isinstance(provedor, sync.CloudflareSyncProvider)
    assert provedor.api_key == ""
    assert provedor.base_url.startswith("https://zion-sync.exemplo")


def test_provedor_supabase_direto():
    provedor = sync.get_sync_provider({"sync": {
        "enabled": True, "supabase_url": "https://xyz.supabase.co",
        "supabase_key": "anon-123"}})
    assert isinstance(provedor, sync.SupabaseSyncProvider)
    assert provedor.base_url == "https://xyz.supabase.co/rest/v1"


def test_supabase_sem_url_ou_chave_falha():
    with pytest.raises(ValueError):
        sync.SupabaseSyncProvider("", "anon-123")
    with pytest.raises(ValueError):
        sync.SupabaseSyncProvider("https://xyz.supabase.co", "")
    with pytest.raises(ValueError):
        sync.CloudflareSyncProvider("")


def test_migracao_updated_at_existe(conn):
    for tabela in ("products", "customers"):
        colunas = [l[1] for l in conn.execute(
            f"PRAGMA table_info({tabela})").fetchall()]
        assert "updated_at" in colunas
    colunas_fila = [l[1] for l in conn.execute(
        "PRAGMA table_info(sync_queue)").fetchall()]
    assert {"entidade", "local_id", "operacao", "payload", "status",
            "tentativas", "created_at"} <= set(colunas_fila)


# ---------------------------------------------------------------------------
# Fila local
# ---------------------------------------------------------------------------

def test_enfileirar_e_listar_pendentes(conn):
    item_id = sync.enfileirar(conn, "produto", 1, "criar",
                              {"local_id": 1, "name": "Teste"})
    assert item_id > 0
    assert sync.contar_pendentes(conn) == 1
    pendentes = sync.listar_pendentes(conn)
    assert len(pendentes) == 1
    assert pendentes[0]["entidade"] == "produto"
    assert pendentes[0]["status"] == "pendente"
    assert pendentes[0]["tentativas"] == 0


def test_enfileirar_entidade_ou_operacao_invalida_falha(conn):
    with pytest.raises(ValueError):
        sync.enfileirar(conn, "fornecedor", 1, "criar", {"local_id": 1})
    with pytest.raises(ValueError):
        sync.enfileirar(conn, "produto", 1, "enviar", {"local_id": 1})
    with pytest.raises(ValueError):
        sync.enfileirar(conn, "produto", 1, "criar", None)


def test_enfileirar_deduplica_atualizacao_pendente(conn):
    sync.enfileirar(conn, "produto", 7, "criar",
                    {"local_id": 7, "name": "Antigo"})
    sync.enfileirar(conn, "produto", 7, "atualizar",
                    {"local_id": 7, "name": "Novo"})
    assert sync.contar_pendentes(conn) == 1
    pendente = sync.listar_pendentes(conn)[0]
    assert "Novo" in pendente["payload"]
    assert pendente["operacao"] == "atualizar"


def test_marcar_enviado(conn):
    item_id = sync.enfileirar(conn, "cliente", 2, "criar", {"local_id": 2})
    sync.marcar_enviado(conn, item_id)
    assert sync.contar_pendentes(conn) == 0
    assert sync.listar_fila(conn)[0]["status"] == "enviado"


def test_marcar_erro_incrementa_e_vira_erro_apos_5(conn):
    item_id = sync.enfileirar(conn, "produto", 3, "criar", {"local_id": 3})
    for tentativa in range(1, 5):
        item = sync.marcar_erro(conn, item_id, "falha de rede")
        assert item["tentativas"] == tentativa
        assert item["status"] == "pendente"
    item = sync.marcar_erro(conn, item_id, "falha de rede")
    assert item["tentativas"] == 5
    assert item["status"] == "erro"
    assert "falha de rede" in item["ultimo_erro"]


# ---------------------------------------------------------------------------
# Payloads e ganchos de enfileiramento
# ---------------------------------------------------------------------------

def test_criar_produto_enfileira_e_carimba_updated_at(conn):
    user = admin(conn)
    produto = create_product(conn, user, {
        "name": "Ração Teste Sync", "barcode": "7890000000001",
        "category": "Teste", "unit": "un", "cost_price": 5.0,
        "sale_price": 9.9, "stock": 10, "min_stock": 1, "bulk": False})
    assert produto["updated_at"]
    assert sync.contar_pendentes(conn) == 1
    item = sync.listar_pendentes(conn)[0]
    assert item["entidade"] == "produto"
    assert item["local_id"] == produto["id"]


def test_atualizar_produto_e_cliente_enfileiram(conn):
    user = admin(conn)
    produto = produto_por_nome(conn, "Ração Cão Adulto Granel")
    update_product(conn, user, produto["id"], {
        "name": produto["name"], "barcode": produto["barcode"],
        "category": produto["category"], "unit": "kg",
        "cost_price": 7.2, "sale_price": 12.9, "stock": 120,
        "min_stock": 20, "bulk": True})
    cliente = dict(conn.execute(
        "SELECT * FROM customers WHERE name = 'Maria da Silva'").fetchone())
    update_customer(conn, user, cliente["id"], {
        "name": "Maria da Silva", "cpf_cnpj": "529.982.247-25",
        "phone": "(21) 98888-1111", "address": cliente["address"],
        "credit_limit": 600.0})
    assert sync.contar_pendentes(conn) == 2
    entidades = {i["entidade"] for i in sync.listar_pendentes(conn)}
    assert entidades == {"produto", "cliente"}


def test_venda_enfileira_e_cancelamento_tambem(conn):
    user = admin(conn)
    abrir_caixa(conn, user)
    venda = vender(conn, user)
    assert sync.contar_pendentes(conn) == 1
    assert sync.listar_pendentes(conn)[0]["entidade"] == "venda"
    cancel_sale(conn, user, venda["id"])
    # Venda criada + cancelamento (deduplicado: 1 item, operação atualizar).
    assert sync.contar_pendentes(conn) == 1
    item = sync.listar_pendentes(conn)[0]
    assert item["operacao"] == "atualizar"
    assert "cancelada" in item["payload"]


def test_ajuste_estoque_enfileira(conn):
    user = admin(conn)
    produto = produto_por_nome(conn, "Ração Cão Adulto Granel")
    adjust_stock(conn, user, produto["id"], 5, "Contagem")
    assert sync.contar_pendentes(conn) == 1
    item = sync.listar_pendentes(conn)[0]
    assert item["entidade"] == "estoque"
    assert item["local_id"] == produto["id"]


def test_payload_venda_traz_itens_e_pagamentos(conn):
    user = admin(conn)
    abrir_caixa(conn, user)
    venda = vender(conn, user, qtd=2.5)
    payload = sync.payload_venda(conn, venda["id"])
    assert payload["local_id"] == venda["id"]
    assert len(payload["items"]) == 1
    assert payload["items"][0]["qty"] == 2.5
    assert payload["payments"][0]["method"] == "dinheiro"


# ---------------------------------------------------------------------------
# Provedor mock e sincronização completa
# ---------------------------------------------------------------------------

def test_mock_push_e_pull_redondo(conn):
    provedor = sync.MockSyncProvider()
    assert provedor.test_connection()[0] is True
    provedor.push({"entidade": "produto", "local_id": 99,
                   "operacao": "criar",
                   "payload": {"local_id": 99, "name": "Remoto",
                               "updated_at": "2026-12-18T10:00:00"}})
    mudancas = provedor.pull("1970-01-01T00:00:00")
    assert len(mudancas) == 1
    assert mudancas[0]["payload"]["name"] == "Remoto"


def test_sincronizar_envia_fila_e_limpa_pendentes(conn):
    user = admin(conn)
    abrir_caixa(conn, user)
    vender(conn, user)
    assert sync.contar_pendentes(conn) == 1
    resultado = sync.sincronizar(conn, provider=sync.MockSyncProvider(),
                                 usuario=user)
    assert resultado["status"] == "sincronizado"
    assert resultado["enviados"] == 1
    assert resultado["falhas"] == 0
    assert sync.contar_pendentes(conn) == 0
    assert sync.obter_ultima_sincronizacao(conn)


def test_sincronizar_desligado_nao_toca_na_fila(conn):
    user = admin(conn)
    abrir_caixa(conn, user)
    vender(conn, user)
    resultado = sync.sincronizar(conn, provider=None, settings={
        "sync": {"enabled": False}})
    assert resultado["status"] == "desligado"
    assert sync.contar_pendentes(conn) == 1


def test_sincronizar_com_provedor_que_falha_marca_erro(conn):
    class ProvedorQuebrado(sync.SyncProvider):
        nome = "quebrado"

        def push(self, item):
            raise ConnectionError("sem internet")

        def pull(self, desde):
            raise ConnectionError("sem internet")

        def test_connection(self):
            return (False, "sem internet")

    user = admin(conn)
    abrir_caixa(conn, user)
    vender(conn, user)
    resultado = sync.sincronizar(conn, provider=ProvedorQuebrado(),
                                 usuario=user)
    assert resultado["status"] == "erro"
    assert resultado["falhas"] == 2  # 1 envio + 1 baixa
    item = sync.listar_fila(conn)[0]
    assert item["tentativas"] == 1
    assert item["status"] == "pendente"
    status = sync.get_sync_status(conn, {"sync": {
        "enabled": True, "supabase_url": "https://xyz.supabase.co",
        "supabase_key": "anon"}})
    assert status["status"] in ("pendente", "erro")
    assert status["ultimo_erro"]


def test_download_produto_novo_e_atualizacao_recente(conn):
    provedor = sync.MockSyncProvider()
    provedor.push({"entidade": "produto", "local_id": 500,
                   "operacao": "criar",
                   "payload": {"local_id": 500, "name": "Do Mobile",
                               "barcode": "7899999999999",
                               "category": "Teste", "unit": "un",
                               "cost_price": 1.0, "sale_price": 2.0,
                               "stock": 3, "min_stock": 0, "bulk": False,
                               "active": True,
                               "updated_at": "2026-12-18T10:00:00"}})
    resultado = sync.sincronizar(conn, provider=provedor)
    assert resultado["aplicados"] == 1
    assert produto_por_nome(conn, "Do Mobile")["sale_price"] == 2.0


def test_download_ignora_versao_remota_mais_antiga(conn):
    user = admin(conn)
    produto = create_product(conn, user, {
        "name": "Local Novo", "barcode": "7890000000002", "category": "T",
        "unit": "un", "cost_price": 1.0, "sale_price": 50.0, "stock": 1,
        "min_stock": 0, "bulk": False})
    provedor = sync.MockSyncProvider()
    # Versão remota antiga (antes do updated_at local): não pode vencer.
    provedor.remoto["products"][produto["id"]] = {
        "local_id": produto["id"], "name": "Local Novo",
        "sale_price": 5.0, "updated_at": "2020-01-01T00:00:00"}
    resultado = sync.aplicar_download(conn, provedor.pull(
        "1970-01-01T00:00:00"))
    assert resultado["ignorados"] == 1
    assert produto_por_nome(conn, "Local Novo")["sale_price"] == 50.0


def test_download_venda_existente_nunca_sobrescrita(conn):
    user = admin(conn)
    abrir_caixa(conn, user)
    venda = vender(conn, user)
    total_local = venda["total"]
    provedor = sync.MockSyncProvider()
    provedor.remoto["sales"][venda["id"]] = {
        "local_id": venda["id"], "total": 9999.0, "discount": 0,
        "status": "concluida", "created_at": "2026-12-18 10:00:00",
        "updated_at": "2026-12-18T12:00:00", "items": [], "payments": []}
    resultado = sync.aplicar_download(conn, provedor.pull(
        "1970-01-01T00:00:00"))
    assert resultado["ignorados"] == 1
    linha = conn.execute(
        "SELECT total FROM sales WHERE id = ?", (venda["id"],)).fetchone()
    assert linha["total"] == total_local


def test_download_venda_nova_do_mobile_e_inserida(conn):
    provedor = sync.MockSyncProvider()
    provedor.remoto["sales"][900] = {
        "local_id": 900, "customer_local_id": None, "total": 25.0,
        "discount": 0, "status": "concluida",
        "created_at": "2026-12-18 09:00:00",
        "updated_at": "2026-12-18T09:00:00",
        "items": [{"product_local_id": 1, "qty": 1, "unit_price": 25.0,
                   "total": 25.0}],
        "payments": [{"method": "pix", "amount": 25.0}]}
    resultado = sync.aplicar_download(conn, provedor.pull(
        "1970-01-01T00:00:00"))
    assert resultado["aplicados"] == 1
    linha = conn.execute(
        "SELECT * FROM sales WHERE id = 900").fetchone()
    assert linha is not None and linha["total"] == 25.0
    assert len(conn.execute(
        "SELECT * FROM sale_items WHERE sale_id = 900").fetchall()) == 1


def test_status_sync_reflete_fila_e_config(conn):
    settings = {"sync": {"enabled": False}}
    assert sync.get_sync_status(conn, settings)["status"] == "desligado"
    settings = {"sync": {"enabled": True}}
    assert sync.get_sync_status(conn, settings)["status"] == "nao_configurado"
    user = admin(conn)
    abrir_caixa(conn, user)
    vender(conn, user)
    settings = {"sync": {"enabled": True,
                         "supabase_url": "https://xyz.supabase.co",
                         "supabase_key": "anon"}}
    status = sync.get_sync_status(conn, settings)
    assert status["status"] == "pendente"
    assert status["pendentes"] == 1
    assert status["provedor"] == "supabase"
    sync.sincronizar(conn, provider=sync.MockSyncProvider(), usuario=user)
    assert sync.get_sync_status(conn, settings)["status"] == "sincronizado"
