"""Sincronização do Zion System com o app mobile (Supabase + Cloudflare).

Desenho offline-first (o PDV nunca depende da rede):

1. **Fila local** — toda criação/alteração de produto, cliente, venda e
   movimento de estoque entra na tabela ``sync_queue`` do SQLite, com
   status ``pendente``. Sem internet, a fila só cresce; nada trava.
2. **Envio** — ``sincronizar()`` envia a fila em ordem para o provedor
   configurado e marca cada item como ``enviado`` (ou ``erro``, com
   tentativas — após 5 falhas o item fica como ``erro`` e não é
   reenviado sozinho até a próxima sincronização manual).
3. **Baixa** — depois do envio, o provedor busca as mudanças da nuvem
   desde a última sincronização e ``aplicar_download()`` as aplica no
   SQLite local.

**Resolução de conflito** (documentada, simples e previsível):
- Produtos e clientes: **última escrita vence**, comparando
  ``updated_at`` — a versão remota só substitui a local quando é mais
  recente; se a local for mais recente, a remota é ignorada (e a local
  já está na fila de envio, então ela volta para a nuvem).
- Vendas: **nunca são sobrescritas** (append-only). Uma venda que já
  existe localmente é ignorada na baixa, mesmo que a versão remota
  seja diferente; uma venda nova vinda do mobile é inserida com itens
  e pagamentos, sem mexer no estoque local (o estoque é reconciliado
  pelos movimentos de estoque / contagem — ver ``SYNC.md``).
- Movimentos de estoque: são eventos — entram no histórico e ajustam
  o saldo do produto.

**Provedores:**
- ``MockSyncProvider`` — "nuvem" em memória, só para testes e
  demonstração (não usa rede).
- ``SupabaseSyncProvider`` — REST (PostgREST) do Supabase, tabelas
  ``products`` / ``customers`` / ``sales`` / ``sale_items`` /
  ``sale_payments`` / ``stock_moves`` (ver ``SYNC.md`` para o SQL).
  Usa a chave **anon** das configurações; a ``service_role`` nunca
  deve ser usada aqui.
- ``CloudflareSyncProvider`` — igual ao Supabase, mas as chamadas vão
  para um Worker Cloudflare gratuito, que injeta a chave do Supabase
  e faz cache das leituras. Quando ``cloudflare_worker_url`` está
  configurado, ele é usado no lugar da chamada direta.

**Sem credenciais em código.** URL e chave ficam em Configurações
(``config.DEFAULTS["sync"]``) e nunca são gravadas em log. Sem
configuração, ``get_sync_provider()`` devolve ``None`` e o sistema
segue local/offline. Transporte HTTP feito com ``urllib`` (stdlib);
``requests`` não é necessário.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import observability
from .db import agora

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

ENTIDADES = ("produto", "cliente", "venda", "estoque")
OPERACOES = ("criar", "atualizar", "excluir")
STATUS_FILA = ("pendente", "enviado", "erro")

#: Tentativas de envio antes de um item ficar como "erro".
MAX_TENTATIVAS = 5

#: Mapeamento entidade local -> tabela remota (Supabase / Worker).
TABELAS_REMOTAS = {
    "produto": "products",
    "cliente": "customers",
    "venda": "sales",
    "estoque": "stock_moves",
}

#: Chaves do estado de sincronização (tabela ``sync_state``).
_CHAVE_ULTIMA_SYNC = "last_sync_at"
_CHAVE_ULTIMO_ERRO = "last_error"

# Sem sincronização registrada ainda: baixar tudo desde sempre.
_DESDE_SEMPRE = "1970-01-01T00:00:00"


# ---------------------------------------------------------------------------
# Fila local (sync_queue)
# ---------------------------------------------------------------------------

def _linha_para_dict(linha) -> dict | None:
    return dict(linha) if linha is not None else None


def _validar_fila(entidade: str, operacao: str) -> None:
    if entidade not in ENTIDADES:
        raise ValueError(
            f"Entidade de sincronização inválida: '{entidade}'."
            f" Use: {', '.join(ENTIDADES)}.")
    if operacao not in OPERACOES:
        raise ValueError(
            f"Operação de sincronização inválida: '{operacao}'."
            f" Use: {', '.join(OPERACOES)}.")


def enfileirar(conn, entidade: str, local_id: int, operacao: str,
               payload: dict) -> int:
    """Coloca uma mudança na fila de sincronização (e confirma).

    Deduplicação: se já houver um item **pendente** para a mesma
    entidade + id local com operação ``criar``/``atualizar``, o payload
    é atualizado no item existente em vez de criar outro — a nuvem só
    precisa do estado mais recente. Exclusões não são deduplicadas
    (uma exclusão depois de uma atualização precisa vencer).
    """
    _validar_fila(entidade, operacao)
    if payload is None:
        raise ValueError("O payload da sincronização não pode ser vazio.")
    texto = json.dumps(payload, ensure_ascii=False)
    if operacao in ("criar", "atualizar"):
        existente = conn.execute(
            "SELECT id FROM sync_queue WHERE entidade = ? AND local_id = ?"
            " AND status = 'pendente' AND operacao IN ('criar', 'atualizar')"
            " ORDER BY id DESC LIMIT 1",
            (entidade, int(local_id)),
        ).fetchone()
        if existente is not None:
            conn.execute(
                "UPDATE sync_queue SET payload = ?, operacao = ? WHERE id = ?",
                (texto, operacao, existente["id"]),
            )
            conn.commit()
            return int(existente["id"])
    cursor = conn.execute(
        "INSERT INTO sync_queue (entidade, local_id, operacao, payload,"
        " status, tentativas, created_at) VALUES (?, ?, ?, ?, 'pendente',"
        " 0, ?)",
        (entidade, int(local_id), operacao, texto, agora()),
    )
    conn.commit()
    return int(cursor.lastrowid)


def listar_pendentes(conn, limite: int = 100) -> list[dict]:
    """Itens pendentes da fila, em ordem de criação (os mais antigos antes)."""
    linhas = conn.execute(
        "SELECT * FROM sync_queue WHERE status = 'pendente'"
        " ORDER BY id ASC LIMIT ?", (int(limite),),
    ).fetchall()
    return [_linha_para_dict(l) for l in linhas]


def listar_fila(conn, limite: int = 100) -> list[dict]:
    """Itens da fila (todos os status), os mais recentes primeiro."""
    linhas = conn.execute(
        "SELECT * FROM sync_queue ORDER BY id DESC LIMIT ?",
        (int(limite),),
    ).fetchall()
    return [_linha_para_dict(l) for l in linhas]


def contar_pendentes(conn) -> int:
    """Quantos itens ainda aguardam envio."""
    linha = conn.execute(
        "SELECT COUNT(*) AS total FROM sync_queue WHERE status = 'pendente'"
    ).fetchone()
    return int(linha["total"])


def marcar_enviado(conn, item_id: int) -> None:
    """Marca um item da fila como enviado (e confirma)."""
    conn.execute(
        "UPDATE sync_queue SET status = 'enviado', enviado_at = ?"
        " WHERE id = ?",
        (agora(), int(item_id)),
    )
    conn.commit()


def marcar_erro(conn, item_id: int, erro: str) -> dict:
    """Registra uma falha de envio de um item.

    Incrementa ``tentativas``; com ``MAX_TENTATIVAS`` falhas o item
    fica como ``erro`` (não é reenviado sozinho — aparece na tela de
    Sincronização para o operador tentar de novo). Devolve o item.
    """
    linha = conn.execute(
        "SELECT * FROM sync_queue WHERE id = ?", (int(item_id),),
    ).fetchone()
    if linha is None:
        raise ValueError(f"Item {item_id} da fila não encontrado.")
    tentativas = int(linha["tentativas"]) + 1
    status = "erro" if tentativas >= MAX_TENTATIVAS else "pendente"
    conn.execute(
        "UPDATE sync_queue SET tentativas = ?, ultimo_erro = ?, status = ?"
        " WHERE id = ?",
        (tentativas, str(erro)[:500], status, int(item_id)),
    )
    conn.commit()
    linha = conn.execute(
        "SELECT * FROM sync_queue WHERE id = ?", (int(item_id),),
    ).fetchone()
    return _linha_para_dict(linha)


def _obter_estado(conn, chave: str):
    linha = conn.execute(
        "SELECT value FROM sync_state WHERE key = ?", (chave,),
    ).fetchone()
    return linha["value"] if linha is not None else None


def _gravar_estado(conn, chave: str, valor: str) -> None:
    conn.execute(
        "INSERT INTO sync_state (key, value) VALUES (?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (chave, valor),
    )


def obter_ultima_sincronizacao(conn):
    """Data/hora da última sincronização concluída (ou None)."""
    return _obter_estado(conn, _CHAVE_ULTIMA_SYNC)


def obter_ultimo_erro(conn):
    """Último erro de sincronização registrado (ou None)."""
    return _obter_estado(conn, _CHAVE_ULTIMO_ERRO)


# ---------------------------------------------------------------------------
# Payloads (formato que viaja para a nuvem)
# ---------------------------------------------------------------------------

def payload_produto(produto: dict) -> dict:
    """Payload de um produto (o ``local_id`` é o id do SQLite)."""
    produto = produto or {}
    return {
        "local_id": int(produto["id"]),
        "name": produto.get("name"),
        "barcode": produto.get("barcode"),
        "category": produto.get("category"),
        "unit": produto.get("unit"),
        "cost_price": produto.get("cost_price"),
        "sale_price": produto.get("sale_price"),
        "stock": produto.get("stock"),
        "min_stock": produto.get("min_stock"),
        "bulk": bool(produto.get("bulk")),
        "active": bool(produto.get("active", True)),
        "updated_at": produto.get("updated_at") or produto.get("created_at"),
    }


def payload_cliente(cliente: dict) -> dict:
    """Payload de um cliente."""
    cliente = cliente or {}
    return {
        "local_id": int(cliente["id"]),
        "name": cliente.get("name"),
        "cpf_cnpj": cliente.get("cpf_cnpj"),
        "phone": cliente.get("phone"),
        "address": cliente.get("address"),
        "credit_limit": cliente.get("credit_limit"),
        "active": bool(cliente.get("active", True)),
        "updated_at": cliente.get("updated_at") or cliente.get("created_at"),
    }


def payload_venda(conn, sale_id: int) -> dict:
    """Payload de uma venda: venda + itens + pagamentos.

    A venda viaja completa porque o mobile precisa mostrá-la sem
    buscar cada parte separadamente. ``customer_local_id`` é o id
    local do cliente (ou None, para consumidor final).
    """
    venda = conn.execute(
        "SELECT * FROM sales WHERE id = ?", (int(sale_id),),
    ).fetchone()
    if venda is None:
        raise ValueError(f"Venda {sale_id} não encontrada.")
    venda = dict(venda)
    itens = [_linha_para_dict(l) for l in conn.execute(
        "SELECT * FROM sale_items WHERE sale_id = ? ORDER BY id",
        (int(sale_id),),
    ).fetchall()]
    pagamentos = [_linha_para_dict(l) for l in conn.execute(
        "SELECT * FROM sale_payments WHERE sale_id = ? ORDER BY id",
        (int(sale_id),),
    ).fetchall()]
    return {
        "local_id": int(venda["id"]),
        "customer_local_id": venda.get("customer_id"),
        "total": venda.get("total"),
        "discount": venda.get("discount"),
        "status": venda.get("status"),
        "created_at": venda.get("created_at"),
        "updated_at": venda.get("created_at"),
        "items": [
            {"product_local_id": i["product_id"], "qty": i["qty"],
             "unit_price": i["unit_price"], "total": i["total"]}
            for i in itens
        ],
        "payments": [
            {"method": p["method"], "amount": p["amount"]}
            for p in pagamentos
        ],
    }


def payload_estoque(movimento: dict) -> dict:
    """Payload de um movimento de estoque."""
    movimento = movimento or {}
    return {
        "product_local_id": int(movimento["product_id"]),
        "type": movimento.get("type"),
        "qty": movimento.get("qty"),
        "reason": movimento.get("reason"),
        "created_at": movimento.get("created_at"),
    }


# ---------------------------------------------------------------------------
# Provedores
# ---------------------------------------------------------------------------

class SyncProvider:
    """Interface de um provedor de sincronização.

    ``push(item)`` envia um item da fila (dict com ``entidade``,
    ``local_id`` e ``payload`` já decodificado) e levanta exceção em
    caso de falha. ``pull(desde)`` devolve as mudanças remotas desde
    ``desde`` (ISO) como lista de dicts ``{"entidade", "local_id",
    "payload", "updated_at"}``. ``test_connection()`` devolve
    ``(ok, mensagem)`` sem levantar exceção.
    """

    nome = "base"

    def push(self, item: dict) -> None:
        """Envia um item da fila. Levanta exceção se falhar."""
        raise NotImplementedError

    def pull(self, desde: str) -> list[dict]:
        """Mudanças remotas desde ``desde`` (ISO)."""
        raise NotImplementedError

    def test_connection(self) -> tuple[bool, str]:
        """Testa a conexão. Devolve (ok, mensagem) — nunca levanta."""
        raise NotImplementedError


class MockSyncProvider(SyncProvider):
    """Provedor em memória (testes e demonstração — sem rede).

    Guarda as linhas remotas em ``self.remoto`` (``{tabela:
    {local_id: linha}}``) e simula o comportamento do Supabase:
    upsert por ``local_id`` em produtos/clientes, append-only em
    vendas (uma venda existente não é sobrescrita no ``push``? Não —
    no envio o upsert é idempotente; o append-only vale para a
    *baixa*, em ``aplicar_download``).
    """

    nome = "mock"

    def __init__(self):
        self.remoto: dict[str, dict] = {t: {} for t in TABELAS_REMOTAS.values()}

    def push(self, item: dict) -> None:
        entidade = item["entidade"]
        payload = item["payload"]
        if entidade == "venda":
            self.remoto["sales"][int(payload["local_id"])] = dict(payload)
            for sub in payload.get("items", []):
                chave = (int(payload["local_id"]),
                         int(sub["product_local_id"]))
                self.remoto.setdefault("sale_items", {})[chave] = dict(sub)
            for pag in payload.get("payments", []):
                chave = (int(payload["local_id"]), pag["method"])
                self.remoto.setdefault("sale_payments", {})[chave] = dict(pag)
            return
        if entidade == "estoque":
            chave = (int(payload["product_local_id"]), payload.get("created_at"))
            self.remoto["stock_moves"][chave] = dict(payload)
            return
        tabela = TABELAS_REMOTAS[entidade]
        if item["operacao"] == "excluir":
            self.remoto[tabela].pop(int(payload["local_id"]), None)
            return
        self.remoto[tabela][int(payload["local_id"])] = dict(payload)

    def pull(self, desde: str) -> list[dict]:
        mudancas = []
        for entidade, tabela in (("produto", "products"),
                                 ("cliente", "customers")):
            for local_id, linha in self.remoto[tabela].items():
                if (linha.get("updated_at") or "") > desde:
                    mudancas.append({
                        "entidade": entidade, "local_id": int(local_id),
                        "payload": dict(linha),
                        "updated_at": linha.get("updated_at"),
                    })
        for local_id, venda in self.remoto["sales"].items():
            if (venda.get("updated_at") or "") > desde:
                mudancas.append({
                    "entidade": "venda", "local_id": int(local_id),
                    "payload": dict(venda),
                    "updated_at": venda.get("updated_at"),
                })
        return mudancas

    def test_connection(self) -> tuple[bool, str]:
        return (True, "Provedor de demonstração (mock) — sem rede.")


class SupabaseSyncProvider(SyncProvider):
    """Provedor Supabase via REST (PostgREST), só com ``urllib`` (stdlib).

    ``supabase_url`` é a URL do projeto (ex.:
    ``https://xyzcompany.supabase.co``) e ``supabase_key`` é a chave
    **anon** — nunca a ``service_role``. As tabelas são as do
    ``SYNC.md`` (``products``, ``customers``, ``sales``, ``sale_items``,
    ``sale_payments``, ``stock_moves``), todas com ``local_id`` único e
    ``updated_at``. O envio usa upsert (``Prefer:
    resolution=merge-duplicates`` + ``on_conflict=local_id``).
    """

    nome = "supabase"

    def __init__(self, supabase_url: str, supabase_key: str,
                 timeout: float = 15.0):
        url = (supabase_url or "").strip().rstrip("/")
        chave = (supabase_key or "").strip()
        if not url or not chave:
            raise ValueError(
                "Supabase não configurado: informe a URL do projeto e a"
                " chave anon em Configurações > Sincronização.")
        self.base_url = url + "/rest/v1"
        self.api_key = chave
        self.timeout = timeout

    # -- HTTP (stdlib, sem dependências) ----------------------------------
    def _cabecalhos(self, com_chave: bool = True) -> dict:
        cabecalhos = {"Content-Type": "application/json",
                      "Accept": "application/json",
                      # Upsert: linhas com o mesmo local_id são atualizadas
                      # em vez de duplicadas (on_conflict=local_id).
                      "Prefer": "resolution=merge-duplicates,return=minimal"}
        if com_chave:
            cabecalhos["apikey"] = self.api_key
            cabecalhos["Authorization"] = f"Bearer {self.api_key}"
        return cabecalhos

    def _requisicao(self, metodo: str, caminho: str, corpo=None,
                    parametros=None) -> object:
        url = self.base_url + caminho
        if parametros:
            url += "?" + urllib.parse.urlencode(parametros, doseq=True)
        dados = (json.dumps(corpo).encode("utf-8")
                 if corpo is not None else None)
        requisicao = urllib.request.Request(
            url, data=dados, method=metodo,
            headers=self._cabecalhos())
        try:
            with urllib.request.urlopen(
                    requisicao, timeout=self.timeout) as resposta:
                texto = resposta.read().decode("utf-8")
                return json.loads(texto) if texto.strip() else []
        except urllib.error.HTTPError as exc:
            detalhe = exc.read().decode("utf-8", "replace")[:300]
            raise ConnectionError(
                f"Supabase devolveu HTTP {exc.code}: {detalhe or exc.reason}")
        except urllib.error.URLError as exc:
            raise ConnectionError(
                f"Não foi possível falar com o Supabase: {exc.reason}."
                " Verifique a internet e a URL do projeto.")

    def _upsert(self, tabela: str, linha: dict) -> None:
        self._requisicao(
            "POST", f"/{tabela}",
            corpo=[linha] if isinstance(linha, dict) else linha,
            parametros={"on_conflict": "local_id"},
        )

    # -- SyncProvider ------------------------------------------------------
    def push(self, item: dict) -> None:
        entidade = item["entidade"]
        payload = item["payload"]
        if entidade == "venda":
            linha = {k: payload.get(k) for k in (
                "local_id", "customer_local_id", "total", "discount",
                "status", "created_at", "updated_at")}
            linha["customer_local_id"] = payload.get("customer_local_id")
            self._upsert("sales", linha)
            for sub in payload.get("items", []):
                self._requisicao(
                    "POST", "/sale_items",
                    corpo=[{"sale_local_id": int(payload["local_id"]),
                            "product_local_id": int(sub["product_local_id"]),
                            "qty": sub["qty"],
                            "unit_price": sub["unit_price"],
                            "total": sub["total"]}],
                    parametros={"on_conflict":
                                "sale_local_id,product_local_id"},
                )
            self._requisicao(
                "DELETE",
                f"/sale_payments?sale_local_id=eq.{int(payload['local_id'])}")
            for pag in payload.get("payments", []):
                self._requisicao(
                    "POST", "/sale_payments",
                    corpo=[{"sale_local_id": int(payload["local_id"]),
                            "method": pag["method"],
                            "amount": pag["amount"]}])
            return
        if entidade == "estoque":
            self._requisicao("POST", "/stock_moves", corpo=[{
                "product_local_id": int(payload["product_local_id"]),
                "type": payload.get("type"), "qty": payload.get("qty"),
                "reason": payload.get("reason"),
                "created_at": payload.get("created_at")}])
            return
        tabela = TABELAS_REMOTAS[entidade]
        if item["operacao"] == "excluir":
            self._requisicao(
                "DELETE",
                f"/{tabela}?local_id=eq.{int(payload['local_id'])}")
            return
        self._upsert(tabela, dict(payload))

    def pull(self, desde: str) -> list[dict]:
        mudancas = []
        for entidade, tabela in (("produto", "products"),
                                 ("cliente", "customers"),
                                 ("venda", "sales")):
            linhas = self._requisicao(
                "GET", f"/{tabela}",
                parametros={"select": "*",
                            "updated_at": f"gt.{desde}",
                            "order": "updated_at.asc",
                            "limit": "500"})
            for linha in linhas or []:
                mudancas.append({
                    "entidade": entidade,
                    "local_id": int(linha["local_id"]),
                    "payload": dict(linha),
                    "updated_at": linha.get("updated_at"),
                })
        return mudancas

    def test_connection(self) -> tuple[bool, str]:
        try:
            self._requisicao(
                "GET", "/products",
                parametros={"select": "local_id", "limit": "1"})
        except ConnectionError as exc:
            mensagem = str(exc)
            if "401" in mensagem or "403" in mensagem:
                return (False, "Chave do Supabase inválida ou sem acesso"
                               " (HTTP 401/403). Confira a chave anon.")
            if "404" in mensagem:
                return (False, "Tabela 'products' não encontrada no"
                               " Supabase. Rode o SQL do SYNC.md.")
            return (False, mensagem)
        except Exception as exc:  # noqa: BLE001 - teste não pode levantar
            return (False, f"Falha ao testar a conexão: {exc}")
        return (True, "Conexão com o Supabase OK.")


class CloudflareSyncProvider(SupabaseSyncProvider):
    """Provedor via Worker Cloudflare (proxy + cache na frente do Supabase).

    O app chama ``{worker_url}/rest/v1/...`` **sem** enviar a chave do
    Supabase: o Worker (ver ``sync/cloudflare-worker.js``) injeta a
    chave anon a partir dos segredos dele e repassa para o Supabase.
    Assim a chave não fica no aplicativo instalado na loja. O Worker
    também faz cache das leituras (GET) por 60 segundos.
    """

    nome = "cloudflare"

    def __init__(self, worker_url: str, timeout: float = 15.0):
        url = (worker_url or "").strip().rstrip("/")
        if not url:
            raise ValueError(
                "Worker Cloudflare não configurado: informe a URL do"
                " Worker em Configurações > Sincronização.")
        self.base_url = url + "/rest/v1"
        self.api_key = ""
        self.timeout = timeout

    def _cabecalhos(self, com_chave: bool = True) -> dict:
        # A chave é injetada pelo Worker; o app não a envia.
        return {"Content-Type": "application/json",
                "Accept": "application/json",
                "Prefer": "resolution=merge-duplicates,return=minimal"}


def get_sync_provider(settings: dict):
    """Devolve o provedor configurado, ou None (sincronização desligada).

    Ordem: Worker Cloudflare (se ``cloudflare_worker_url`` preenchida) >
    Supabase direto (URL + chave anon) > None. Sem ``enabled=True``,
    sempre None — o sistema segue local/offline.
    """
    sync = (settings or {}).get("sync") or {}
    if not sync.get("enabled"):
        return None
    worker_url = (sync.get("cloudflare_worker_url") or "").strip()
    if worker_url:
        return CloudflareSyncProvider(worker_url)
    url = (sync.get("supabase_url") or "").strip()
    chave = (sync.get("supabase_key") or "").strip()
    if not url or not chave:
        return None
    return SupabaseSyncProvider(url, chave)


# ---------------------------------------------------------------------------
# Baixa (download) — aplicar mudanças remotas no SQLite local
# ---------------------------------------------------------------------------

def _remoto_mais_recente(remoto: str | None, local: str | None) -> bool:
    """True quando o ``updated_at`` remoto é mais recente que o local.

    Sem ``updated_at`` local (registro antigo), a versão remota vence.
    Comparação por string ISO funciona porque o formato é ordenável.
    """
    if not remoto:
        return False
    if not local:
        return True
    return str(remoto) > str(local)


def aplicar_download(conn, mudancas: list[dict]) -> dict:
    """Aplica mudanças remotas no banco local. Devolve o resumo.

    - Produto/cliente: última escrita vence por ``updated_at``.
    - Venda: append-only — se já existe localmente, é ignorada; se é
      nova, é inserida com itens e pagamentos (sem mexer no estoque).
    - Estoque: o movimento entra no histórico e ajusta o saldo.
    """
    aplicados = 0
    ignorados = 0
    for mudanca in mudancas or []:
        entidade = mudanca.get("entidade")
        local_id = int(mudanca.get("local_id"))
        payload = mudanca.get("payload") or {}
        atualizado = mudanca.get("updated_at") or payload.get("updated_at")
        try:
            if entidade == "produto":
                existente = conn.execute(
                    "SELECT * FROM products WHERE id = ?",
                    (local_id,)).fetchone()
                if existente is None:
                    conn.execute(
                        "INSERT INTO products (id, name, barcode, category,"
                        " unit, cost_price, sale_price, stock, min_stock,"
                        " bulk, active, created_at, updated_at) VALUES"
                        " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (local_id, payload.get("name"),
                         payload.get("barcode"), payload.get("category"),
                         payload.get("unit") or "un",
                         payload.get("cost_price") or 0,
                         payload.get("sale_price") or 0,
                         payload.get("stock") or 0,
                         payload.get("min_stock") or 0,
                         1 if payload.get("bulk") else 0,
                         1 if payload.get("active", True) else 0,
                         payload.get("created_at") or agora(), atualizado))
                    aplicados += 1
                elif _remoto_mais_recente(atualizado, existente["updated_at"]):
                    conn.execute(
                        "UPDATE products SET name=?, barcode=?, category=?,"
                        " unit=?, cost_price=?, sale_price=?, stock=?,"
                        " min_stock=?, bulk=?, active=?, updated_at=?"
                        " WHERE id=?",
                        (payload.get("name"), payload.get("barcode"),
                         payload.get("category"),
                         payload.get("unit") or "un",
                         payload.get("cost_price") or 0,
                         payload.get("sale_price") or 0,
                         payload.get("stock") or 0,
                         payload.get("min_stock") or 0,
                         1 if payload.get("bulk") else 0,
                         1 if payload.get("active", True) else 0,
                         atualizado, local_id))
                    aplicados += 1
                else:
                    ignorados += 1
            elif entidade == "cliente":
                existente = conn.execute(
                    "SELECT * FROM customers WHERE id = ?",
                    (local_id,)).fetchone()
                if existente is None:
                    conn.execute(
                        "INSERT INTO customers (id, name, cpf_cnpj, phone,"
                        " address, credit_limit, active, created_at,"
                        " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (local_id, payload.get("name"),
                         payload.get("cpf_cnpj"), payload.get("phone"),
                         payload.get("address"),
                         payload.get("credit_limit") or 0,
                         1 if payload.get("active", True) else 0,
                         payload.get("created_at") or agora(), atualizado))
                    aplicados += 1
                elif _remoto_mais_recente(atualizado, existente["updated_at"]):
                    conn.execute(
                        "UPDATE customers SET name=?, cpf_cnpj=?, phone=?,"
                        " address=?, credit_limit=?, active=?, updated_at=?"
                        " WHERE id=?",
                        (payload.get("name"), payload.get("cpf_cnpj"),
                         payload.get("phone"), payload.get("address"),
                         payload.get("credit_limit") or 0,
                         1 if payload.get("active", True) else 0,
                         atualizado, local_id))
                    aplicados += 1
                else:
                    ignorados += 1
            elif entidade == "venda":
                existente = conn.execute(
                    "SELECT id FROM sales WHERE id = ?", (local_id,)).fetchone()
                if existente is not None:
                    # Append-only: venda local nunca é sobrescrita.
                    ignorados += 1
                    continue
                conn.execute(
                    "INSERT INTO sales (id, cash_register_id, user_id,"
                    " customer_id, total, discount, status, created_at)"
                    " VALUES (?, NULL, NULL, ?, ?, ?, ?, ?)",
                    (local_id, payload.get("customer_local_id"),
                     payload.get("total") or 0,
                     payload.get("discount") or 0,
                     payload.get("status") or "concluida",
                     payload.get("created_at") or agora()))
                for item in payload.get("items", []):
                    conn.execute(
                        "INSERT INTO sale_items (sale_id, product_id, qty,"
                        " unit_price, total) VALUES (?, ?, ?, ?, ?)",
                        (local_id, int(item["product_local_id"]),
                         item["qty"], item["unit_price"], item["total"]))
                for pag in payload.get("payments", []):
                    conn.execute(
                        "INSERT INTO sale_payments (sale_id, method, amount)"
                        " VALUES (?, ?, ?)",
                        (local_id, pag["method"], pag["amount"]))
                aplicados += 1
            elif entidade == "estoque":
                produto = conn.execute(
                    "SELECT * FROM products WHERE id = ?",
                    (int(payload["product_local_id"]),)).fetchone()
                if produto is None:
                    ignorados += 1
                    continue
                conn.execute(
                    "INSERT INTO stock_moves (product_id, type, qty, reason,"
                    " user_id, created_at) VALUES (?, ?, ?, ?, NULL, ?)",
                    (int(payload["product_local_id"]),
                     payload.get("type") or "ajuste",
                     float(payload.get("qty") or 0),
                     payload.get("reason") or "Sincronização",
                     payload.get("created_at") or agora()))
                conn.execute(
                    "UPDATE products SET stock = stock + ?, updated_at = ?"
                    " WHERE id = ?",
                    (float(payload.get("qty") or 0), agora(),
                     int(payload["product_local_id"])))
                aplicados += 1
            else:
                ignorados += 1
        except Exception:
            # Uma mudança ruim não aborta o resto da baixa.
            ignorados += 1
    conn.commit()
    return {"aplicados": aplicados, "ignorados": ignorados}


# ---------------------------------------------------------------------------
# Status e sincronização completa
# ---------------------------------------------------------------------------

def get_sync_status(conn, settings: dict) -> dict:
    """Status da sincronização para a tela (sem tocar na rede).

    ``status``: ``desligado`` (sync.enabled=False), ``nao_configurado``
    (ligado, mas sem provedor), ``sincronizado`` (sem pendências),
    ``pendente`` (há itens na fila) ou ``erro`` (última tentativa
    falhou). ``ultima_sincronizacao`` é a hora da última sincronização
    concluída (ou None).
    """
    sync = (settings or {}).get("sync") or {}
    habilitado = bool(sync.get("enabled"))
    provedor = get_sync_provider(settings) if habilitado else None
    pendentes = contar_pendentes(conn)
    ultima = obter_ultima_sincronizacao(conn)
    erro = obter_ultimo_erro(conn)
    if not habilitado:
        status = "desligado"
    elif provedor is None:
        status = "nao_configurado"
    elif erro and pendentes > 0:
        status = "erro"
    elif pendentes > 0:
        status = "pendente"
    else:
        status = "sincronizado"
    return {
        "habilitado": habilitado,
        "configurado": provedor is not None,
        "provedor": provedor.nome if provedor is not None else None,
        "pendentes": pendentes,
        "ultima_sincronizacao": ultima,
        "ultimo_erro": erro,
        "status": status,
    }


@observability.observado("sync.sincronizar")
def sincronizar(conn, provider=None, settings=None, usuario=None) -> dict:
    """Executa uma sincronização completa: envia a fila e baixa mudanças.

    ``provider`` pode ser passado (testes/mock) ou resolvido de
    ``settings``. Sem provedor, devolve ``status="desligado"`` e não
    toca na fila. Um item que falha no envio é marcado como erro e os
    demais continuam; uma falha na baixa não desfaz os envios.
    """
    inicio = time.perf_counter()
    provedor = provider
    if provedor is None and settings is not None:
        provedor = get_sync_provider(settings)
    if provedor is None:
        return {
            "status": "desligado", "enviados": 0, "falhas": 0,
            "baixados": 0, "aplicados": 0, "ignorados": 0,
            "erros": ["Sincronização desligada ou sem configuração."],
        }
    enviados = 0
    falhas = 0
    erros = []
    for item in listar_pendentes(conn, limite=500):
        try:
            provedor.push({
                "entidade": item["entidade"],
                "local_id": item["local_id"],
                "operacao": item["operacao"],
                "payload": json.loads(item["payload"]),
            })
            marcar_enviado(conn, item["id"])
            enviados += 1
        except Exception as exc:  # noqa: BLE001 - erro por item, sem abortar
            falhas += 1
            erros.append(f"Item {item['id']} ({item['entidade']}"
                         f" {item['local_id']}): {exc}")
            marcar_erro(conn, item["id"], str(exc))
    desde = obter_ultima_sincronizacao(conn)
    desde_iso = (desde or _DESDE_SEMPRE).replace(" ", "T")
    aplicados = 0
    ignorados = 0
    baixados = 0
    try:
        mudancas = provedor.pull(desde_iso)
        baixados = len(mudancas)
        resultado = aplicar_download(conn, mudancas)
        aplicados = resultado["aplicados"]
        ignorados = resultado["ignorados"]
    except Exception as exc:  # noqa: BLE001 - falha na baixa não desfaz envios
        falhas += 1
        erros.append(f"Baixa de mudanças falhou: {exc}")
    agora_txt = agora()
    _gravar_estado(conn, _CHAVE_ULTIMA_SYNC, agora_txt)
    if erros:
        _gravar_estado(conn, _CHAVE_ULTIMO_ERRO, erros[-1][:500])
    else:
        conn.execute("DELETE FROM sync_state WHERE key = ?",
                     (_CHAVE_ULTIMO_ERRO,))
    conn.commit()
    observability.registrar_operacao(
        "sync.sincronizar", usuario=usuario,
        duracao_ms=(time.perf_counter() - inicio) * 1000,
        status="ok" if not erros else "erro",
        erro=erros[-1] if erros else None,
        detalhe=f"{enviados} enviados, {aplicados} aplicados na baixa.")
    return {
        "status": "erro" if erros else "sincronizado",
        "enviados": enviados, "falhas": falhas,
        "baixados": baixados, "aplicados": aplicados,
        "ignorados": ignorados, "erros": erros,
        "ultima_sincronizacao": agora_txt,
    }
