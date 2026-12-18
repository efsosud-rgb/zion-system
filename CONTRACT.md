# Zion System — Contrato de interfaces (NÃO mudar assinaturas sem avisar o coordenador)

Projeto em `~/workspace/zion-system/`. Python 3.11+, Tkinter + SQLite. Pacote `zion/`.
Paleta: marrom escuro #2E1A0E, dourado #D9A441, creme #F7F3EA, texto #2E1A0E.
Moeda: BRL, valores em centavos internamente? NÃO — usar float com round(2) e Decimal apenas onde
crítico; padronizar: valores monetários como float em reais, arredondados a 2 casas em cada operação.
Datas: ISO `YYYY-MM-DD HH:MM:SS` (texto no SQLite).

## Permissões (strings exatas)
- `venda.criar`, `venda.cancelar`, `preco.alterar`, `desconto.alto` (desconto > 10%),
  `caixa.abrir`, `caixa.fechar`, `caixa.sangria`, `financeiro.ver`, `financeiro.lancar`,
  `produto.cadastrar`, `produto.editar`, `estoque.ajustar`, `cliente.cadastrar`,
  `usuario.gerenciar`, `config.alterar`, `nfce.emitir`, `nfce.cancelar`, `relatorio.ver`
Papéis e suas permissões (em `zion/services.py`, constante `ROLE_PERMISSIONS`):
- administrador: todas
- gerente: todas exceto `usuario.gerenciar`
- caixa: `venda.criar`, `caixa.abrir`, `caixa.fechar`, `cliente.cadastrar`, `relatorio.ver`
- estoque: `produto.cadastrar`, `produto.editar`, `estoque.ajustar`, `relatorio.ver`

## CHILD 1 — Núcleo (db + services + seed + testes)
Arquivos: `zion/db.py`, `zion/services.py`, `zion/seed.py`, `tests/test_core.py`,
`zion/__init__.py` (com `__version__ = "1.0.0"`).

### zion/db.py
- `DEFAULT_DB_PATH` — caminho padrão do banco (pasta do executável/app; função
  `default_db_path()` retorna `Path` ao lado do script/exe, arquivo `zion.db`).
- `get_connection(path=None) -> sqlite3.Connection` (row_factory = sqlite3.Row, FK on).
- `init_db(conn)` — cria TODAS as tabelas (idempotente, CREATE TABLE IF NOT EXISTS):
  `users(id, name, username UNIQUE, pin_hash, role, active, created_at)`,
  `products(id, name, barcode UNIQUE, category, unit, cost_price, sale_price, stock, min_stock,
    bulk INTEGER 0/1, active, created_at)`, unit em {'kg','un','pct','g'}.
  `customers(id, name, cpf_cnpj, phone, address, credit_limit, active, created_at)`,
  `suppliers(id, name, cnpj, phone, email, active)`,
  `stock_moves(id, product_id FK, type, qty, reason, user_id, created_at)` type em
    {'entrada','saida','ajuste','venda','devolucao'}.
  `cash_registers(id, user_id, opened_at, closed_at, opening_amount, counted_amount,
    expected_amount, difference, status)` status em {'aberto','fechado'}.
  `sales(id, cash_register_id, user_id, customer_id NULL, total, discount, status,
    created_at, nfce_id NULL)` status em {'concluida','cancelada'}.
  `sale_items(id, sale_id FK, product_id FK, qty, unit_price, total)`.
  `sale_payments(id, sale_id FK, method, amount)` method em
    {'dinheiro','pix','debito','credito','fiado'}.
  `finance_entries(id, type, category, description, amount, due_date, paid_date,
    cash_register_id NULL, sale_id NULL, created_at)` type em {'receita','despesa'}.
  `nfce_docs(id, sale_id FK, numero, serie, chave, status, xml_path, ambiente,
    created_at)` status em {'emitida','cancelada','inutilizada','demonstracao','erro'}.
  `audit_log(id, user_id, action, detail, created_at)`.
  `settings(key PRIMARY KEY, value)`.
  v1.3.0: `loyalty_moves(id, customer_id FK, sale_id FK, points, reason,
  created_at)` e `promotions(id, name, product_id NULL FK, category NULL,
  discount_pct, start_date, end_date, active, created_at)`.
- `hash_pin(pin: str) -> str` (hashlib.sha256 com salt fixo de app + salt por usuário? usar
  `hashlib.pbkdf2_hmac` com salt aleatório armazenado como `salt$hash`) e
  `verify_pin(pin, pin_hash) -> bool`.

### zion/services.py
Funções (todas recebem `conn` como 1º arg; levantam `PermissionError` ou `ValueError` com
mensagem em pt-BR quando a regra é violada):
- `authenticate(conn, username, pin) -> dict | None` (usuário ativo; dict com id, name,
  username, role).
- `has_permission(user: dict, perm: str) -> bool` (user pode ser dict com 'role' ou 'permissions').
- `require_permission(user, perm)` — levanta PermissionError se não tiver.
- `get_open_cash_register(conn, user_id=None) -> dict | None`
- `open_cash_register(conn, user, opening_amount: float) -> dict`
- `close_cash_register(conn, user, register_id, counted_amount: float) -> dict`
  (calcula expected = opening + vendas em dinheiro do caixa − sangrias + suprimentos;
  difference = counted − expected; status 'fechado'; exige perm `caixa.fechar`).
- `register_cash_move(conn, user, register_id, kind, amount, reason)` kind em
  {'sangria','suprimento'}; sangria exige `caixa.sangria`; registra em finance_entries
  (despesa/receita categoria 'Caixa') e audit_log.
- `search_products(conn, query: str) -> list[dict]` (por nome LIKE ou barcode exato).
- `create_sale(conn, user, items, payments, customer_id=None, discount=0.0) -> dict`
  items: list[dict] com `product_id`, `qty` (float; kg fracionado permitido se bulk=1),
  `unit_price` (opcional; padrão = sale_price; se diferente, exige `preco.alterar`),
  `discount` por item opcional. payments: list[dict] `method`, `amount`; soma deve ser
  >= total − 0.01 (troco = soma − total, só permitido se houver dinheiro; se só cartão/pix,
  soma deve ser == total). Regras: exige caixa aberto (`get_open_cash_register`), senão
  ValueError "Nenhum caixa aberto"; baixa estoque (stock -= qty; permite ficar negativo
  apenas se produto bulk? NÃO — bloqueia venda se estoque insuficiente, exceto fiado? NÃO:
  sempre bloqueia e levanta ValueError com nome do produto); desconto total > 10% do
  subtotal exige `desconto.alto`; fiado exige customer_id e limite (credit_limit; soma
  fiado em aberto + novo <= limite, senão ValueError); registra stock_moves 'venda',
  finance_entries receita por venda (categoria 'Vendas'), audit_log. Retorna dict da venda
  com `id`, `total`, `change` (troco), `items`, `payments`.
- `cancel_sale(conn, user, sale_id, reason="") -> None` (exige `venda.cancelar`; estorna
  estoque, marca status 'cancelada', estorna finance_entries da venda, audit_log).
- `adjust_stock(conn, user, product_id, qty_delta, reason)` (exige `estoque.ajustar`).
- `get_low_stock(conn) -> list[dict]` (stock <= min_stock e active=1).
- `add_finance_entry(conn, user, type, category, description, amount, due_date=None) -> dict`
  (exige `financeiro.lancar`).
- `dre(conn, start: str, end: str) -> dict` com chaves:
  `receitas`, `cmv` (custo das vendas no período = sum(qty*cost_price dos itens de vendas
  concluídas)), `despesas`, `resultado` (receitas − cmv − despesas), `margem_pct`.
  Datas 'YYYY-MM-DD'.
- `cash_flow(conn, start, end) -> dict` com `previsto` (por due_date), `realizado`
  (por paid_date/created_at) e listas `entradas`, `saidas` (finance_entries no período).
- `sales_report(conn, start, end) -> dict` com `total_vendas`, `qtd_vendas`, `ticket_medio`,
  `por_metodo` (dict method->total), `top_produtos` (lista dicts product_name, qty, total).
- `log_audit(conn, user_id, action, detail)`.

### zion/seed.py
- `seed_demo_data(conn)` — idempotente (só popula se `products` vazio): empresa Garcia Rações
  em settings (`company.name='Garcia Rações'`, `company.tagline='Gestão inteligente para pet shops'`);
  usuários: admin / PIN 1234 / administrador; gerente / PIN 2345 / gerente; caixa / PIN 3456 / caixa;
  estoquista / PIN 4567 / estoque. ~15 produtos reais de pet shop (rações cães/gatos
  filhote/adulto, sachês, petiscos, areia higiênica, shampoo, brinquedo, etc.) com barcode
  fictício 789..., preços em R$, pelo menos 5 com bulk=1 e unit='kg' (ração a granel) e
  preços por kg; 3 clientes (um com credit_limit 500.00); 2 fornecedores; caixa aberto de
  exemplo? NÃO abrir caixa no seed — o app abre na tela de login e o caixa pede abertura.
  Marcar em settings `seed.demo=1`.

### tests/test_core.py (pytest, sem Tkinter, sem rede)
Cobrir: autenticação (ok/errada/inativo), permissões por papel, abertura/fechamento de caixa
(com diferença), venda simples (baixa estoque, total, troco), venda a granel fracionada (2,5 kg),
multi-pagamento, desconto alto sem permissão (falha) e com permissão (ok), alteração de preço
sem/com permissão, venda sem caixa (falha), estoque insuficiente (falha), fiado sem cliente
e acima do limite (falha), cancelamento estorna estoque, DRE com números conhecidos,
fluxo de caixa, estoque mínimo, ajuste de estoque sem permissão (falha).
Rodar com `PYTHONPATH=$HOME/.local/lib/python3.12/site-packages python3 -m pytest tests/ -q`
nesta máquina (sem venv).

## CHILD 2 — Infra/hardware (config + scale + printer + tef + nfce + assets + theme)
Arquivos: `zion/config.py`, `zion/hardware/__init__.py`, `zion/hardware/scale.py`,
`zion/hardware/printer.py`, `zion/hardware/tef.py`, `zion/nfce.py`, `zion/assets.py`,
`zion/theme.py`. NÃO criar `zion/services.py` nem `zion/db.py` (são do Child 1).
Imports de `pyserial` e `python-escpos` DEVEM ser opcionais (try/except ImportError) para
o app abrir sem hardware e sem essas libs instaladas.

### zion/theme.py
Constantes: `BROWN_DARK='#2E1A0E'`, `BROWN='#3A2415'`, `GOLD='#D9A441'`, `GOLD_DARK='#C9972B'`,
`CREAM='#F7F3EA'`, `CREAM_LIGHT='#FAF6EE'`, `TEXT='#2E1A0E'`, `TEXT_MUTED='#6B5B4A'`,
`WHITE='#FFFFFF'`, `GREEN='#2E7D32'`, `RED='#C62828'`, `FONT_TITLE`, `FONT_BODY` etc.

### zion/assets.py
- `GARCIA_LOGO_B64` — ler o conteúdo de `~/workspace/zion-system/zion_logo_b64.txt`
  (base64 do logo Garcia Rações 150x150) e embutir como string; função
  `get_logo_image(size=(110,110))` que retorna `tkinter.PhotoImage` a partir dos bytes
  (usar `base64.b64decode` + `PhotoImage(data=...)`); se falhar, retornar None.
  NÃO apagar o arquivo .txt até o coordenador confirmar.

### zion/config.py
- `DEFAULTS` dict com: `scale: {enabled, port:'COM3', baud:9600, mode:'simulada'|'serial'}`,
  `printer: {enabled, type:'usb'|'rede'|'sistema', vendor_id, product_id, host, port:9100}`,
  `tef: {provider:'mock'|'clisitef'|'paygo'|'manual'}`,
  `nfce: {ambiente:'homologacao', serie:1, numero_proximo:1, emitente:{cnpj,nome,ie,uf,
  endereco}, certificado_path:'', contingencia:False}`,
  `company: {name:'Garcia Rações', ...}`, `backup: {auto:True, pasta:'backups'}`.
- `load_settings(conn) -> dict` (lê tabela settings, mescla com DEFAULTS) e
  `save_settings(conn, settings: dict)`.
- `get_setting(conn, key, default=None)`, `set_setting(conn, key, value)`.

### zion/hardware/scale.py
- `parse_weight_line(line: str) -> float | None` — extrai peso em kg de linhas comuns de
  balança (ex: `"+  1.250 kg"`, `"ST,GS,  2.500kg"`, `"2.5"`); retorna None se inválido.
- `class Scale` (ABC informal): `read_weight() -> float | None`, `is_available() -> bool`.
- `class SimulatedScale(Scale)`: `set_weight(w)`, `read_weight()` retorna o valor setado
  (padrão 1.0); `is_available()` True.
- `class SerialScale(Scale)`: usa pyserial se disponível; `__init__(port, baud=9600, timeout=2)`;
  lê linhas até encontrar peso estável (duas leituras iguais seguidas) ou timeout;
  sem pyserial, `is_available()` False e `read_weight()` None.
- `get_scale(settings: dict) -> Scale` — 'simulada' → SimulatedScale; 'serial' → SerialScale.

### zion/hardware/printer.py
- `format_receipt(sale: dict, company: dict) -> str` — cupom texto 42 colunas: empresa,
  itens, total, pagamentos, troco, data/hora, rodapé "Obrigado pela preferência!".
- `format_danfe_text(nfce: dict) -> str` — DANFE simplificado texto.
- `class ReceiptPrinter`: `print_text(text: str) -> tuple[bool, str]`; implementações:
  `SystemPrinter` (salva em arquivo .txt na pasta do app e tenta abrir diálogo de impressão
  no Windows via `os.startfile(path, 'print')`; retorna (True, caminho)); `EscposPrinter`
  (usa python-escpos se disponível; senão delega para SystemPrinter).
- `get_printer(settings: dict) -> ReceiptPrinter`.

### zion/hardware/tef.py
- `class TEFProvider`: `pay(amount: float, method: str) -> dict` retorna
  `{'approved': bool, 'auth_code': str, 'message': str, 'nsu': str}`.
- `class MockTEF(TEFProvider)`: aprova sempre (valor > 0), gera NSU fictício.
- `class CliSiTefTEF` e `class PayGoTEF`: stubs que levantam `NotImplementedError` com
  mensagem explicando que exigem o software do fornecedor instalado, e documentar no
  docstring os passos de integração.
- `get_tef_provider(settings) -> TEFProvider` ('mock' → MockTEF, 'manual' → MockTEF com
  flag manual? NÃO: 'manual' retorna MockTEF mas o chamador trata como manual; documentar).

### zion/nfce.py
- `class NFeProvider`: `emitir(venda, emitente, ambiente) -> dict` (retorna dict com
  `numero, serie, chave, xml, status, danfe_text`), `consultar(chave)`, `cancelar(chave,
  justificativa)`, `inutilizar(numero, justificativa)`.
- `class DemoNFeProvider(NFeProvider)`: gera chave de 44 dígitos DETERMINÍSTICA a partir
  de (cnpj, numero, serie, data) — sem aleatoriedade que quebre testes; XML válido em
  estrutura (string com tags nfeProc/NFe/infNFe, itens, totais, emitente) com atributo
  claro `<!-- DEMONSTRACAO - SEM VALOR FISCAL -->`; DANFE texto com "DOCUMENTO SEM VALOR
  FISCAL — DEMONSTRAÇÃO"; status 'demonstracao'; consultar/cancelar/inutilizar funcionam
  em memória/dict e retornam mensagens coerentes.
- `gerar_chave_acesso(cnpj, modelo='65', serie, numero, data, uf='RJ', cnf) -> str`
  (44 dígitos com dígito verificador módulo 11).
- `get_nfce_provider(settings) -> NFeProvider` (sempre DemoNFeProvider por enquanto;
  documentar no docstring como plugar pynfe real com certificado A1).
- NÃO afirmar em nenhum texto que emite NFC-e real. Todo texto de demonstração deve dizer
  "demonstração / sem valor fiscal".

## Regras gerais para os dois
- Código em pt-BR (nomes, mensagens, docstrings). Sem dependências além de stdlib, exceto
  imports opcionais de pyserial/python-escpos (Child 2) — o Child 1 usa SÓ stdlib.
- Não criar arquivos fora de `~/workspace/zion-system/`.
- Ao terminar, responder com: arquivos criados, nº de testes e resultado, e qualquer
  decisão de interface que divergiu deste contrato.

## v1.2.0 — Observabilidade e guardrails (adicionado 2026-12-18)
Arquivos novos: `zion/observability.py`, `zion/ui/observabilidade.py`,
`tests/test_observabilidade_guardrails.py`. Sem mudança de assinatura nas
funções existentes (só decorador `@observado`, que não altera comportamento).
- `zion/observability.py` (só stdlib): `configure(log_dir=None, db_path=None)`,
  `reset()`, `registrar_operacao(operacao, usuario, duracao_ms, status, erro,
  detalhe)`, `medir(operacao, usuario)` (context manager), `observado(operacao)`
  (decorador), `ler_eventos(limite, somente_erros)`, `ultimos_erros(limite)`,
  `tempo_medio_ms(operacao=None)`, `erros_por_operacao()`,
  `vendas_por_dia(conn, dias=7)`, `resumo_metricas(conn, dias=7)`,
  `default_log_dir(db_path)`, `get_log_path()`. Log em arquivo: `logs/zion.log`
  (JSON Lines, rotação 1 MB × 5) ao lado do banco; com banco `:memory:`, só memória.
  `main.py` chama `configure()` na inicialização (ou `ZION_LOG_DIR`).
- `zion/services.py` — validadores (levantam ValueError em pt-BR):
  `validar_cpf`, `validar_cnpj`, `validar_cpf_cnpj`, `validar_email`,
  `validar_pin(pin, obrigatorio=True)` (4 a 8 dígitos), `validar_produto`,
  `validar_cliente`, `validar_fornecedor`, `validar_usuario`,
  `validar_emitente_nfce(emitente, exigir_cnpj=False)`,
  `validar_nfce_emissao(venda, emitente, ambiente, numero, serie)`.
  CRUDs com validação + auditoria: `create_product`, `update_product`,
  `desativar_produto`, `create_customer`, `update_customer`,
  `desativar_cliente`, `create_supplier`, `update_supplier`,
  `desativar_fornecedor`, `create_user`, `update_user`, `desativar_usuario`
  (o `admin` não pode ser desativado nem trocar de papel). A UI de cadastros
  usa esses CRUDs (não mais SQL direto). `adjust_stock` não deixa o estoque
  negativo; `add_finance_entry` exige categoria e descrição.
- `zion/ui/observabilidade.py`: `ObservabilidadeFrame` (menu "Logs e métricas",
  permissão `relatorio.ver`); `zion/ui/pdv.py` valida a NFC-e com
  `validar_nfce_emissao` antes de emitir e mede `nfce.emitir`.
- Versão: `zion/__init__.py` `__version__ = "1.2.0"`. Testes: 105 passando
  (74 anteriores + 31 novos).

## v1.3.0 — Capa, fidelidade, promoções e curva ABC (adicionado 2026-12-18)
Arquivos novos: `zion/assets/capa_zion.png` (495x650, recorte da arte
1920x1080 com véu marrom embutido nas faixas de texto), `zion/ui/fidelidade.py`,
`tests/test_fidelidade_promocoes.py`. Sem mudança de assinatura nas funções
existentes, exceto `create_sale` (novo parâmetro opcional
`resgatar_pontos: int = 0`, sem valor padrão alterado no resto) e
`_validar_e_precificar_itens` (retorna agora 4 valores: linhas, subtotal,
desconto manual, desconto de promoção — função interna, só `create_sale` usa).
- `zion/db.py`: tabelas novas `loyalty_moves(id, customer_id FK, sale_id FK,
  points, reason, created_at)` e `promotions(id, name, product_id NULL FK,
  category NULL, discount_pct CHECK 0 < pct <= 100, start_date, end_date,
  active, created_at)` (idempotentes, CREATE TABLE IF NOT EXISTS).
- `zion/config.py`: `DEFAULTS["loyalty"]` — `enabled=True`,
  `reais_por_ponto=10.0`, `pontos_por_faixa=1`, `pontos_para_resgate=100`,
  `valor_resgate=5.0`.
- `zion/services.py` — fidelidade: `get_loyalty_config(conn)`,
  `set_loyalty_config(conn, user, dados)` (exige `config.alterar`),
  `saldo_pontos(conn, customer_id)` (soma de `loyalty_moves`),
  `extrato_pontos(conn, customer_id, limite=50)`,
  `valor_resgate_pontos(conn, customer_id, pontos) -> (pontos_usados, valor)`
  (só blocos completos). Promoções: `validar_promocao(dados, conn=None)`
  (exatamente um escopo: produto OU categoria; desconto 0–100%; início <= fim),
  `create_promotion` / `update_promotion` / `desativar_promocao` (exigem
  `produto.editar`), `listar_promocoes`, `promocoes_vigentes(conn, data=None)`,
  `promocao_para_item(conn, product_id, qty, unit_price, data=None)` (maior %
  vigente). `curva_abc(conn, start, end)` (receita acumulada: A até 80%,
  B até 95%, C o restante). `create_sale` aplica a promoção por item, o
  resgate de pontos (exige cliente com saldo; limitado ao total), acumula
  pontos sobre o total pago e estorna os pontos no `cancel_sale` (movimento
  inverso). O desconto de promoção e o resgate NÃO contam no limite de 10%
  do desconto manual. Retorno da venda ganha `promo_discount`,
  `loyalty_discount`, `loyalty_points_redeemed`, `loyalty_points_earned`.
- `zion/assets.py`: `get_cover_image(size=(495, 650))` (PhotoImage do PNG;
  None se o arquivo faltar) e `_caminho_asset` (dev ou `sys._MEIPASS`).
  `zion/ui/login.py`: painel esquerdo virou Canvas com a capa de fundo e
  os textos desenhados por cima (o véu escuro já está no PNG).
  `zion.spec`: `datas=[('zion/assets/capa_zion.png', 'zion/assets')]` e
  hiddenimport `zion.ui.fidelidade`.
- `zion/ui/fidelidade.py`: `FidelidadeFrame` (menu "Fidelidade e promoções",
  permissão `relatorio.ver`): abas Fidelidade (configuração), Promoções
  (criar/desativar) e Pontos do cliente (saldo + extrato).
  `zion/ui/pdv.py`: mostra o desconto de promoções e o resgate nos totais,
  botão "Resgatar pontos" ao lado do cliente (mostra saldo e valor em
  resgate) e passa `resgatar_pontos` a `create_sale`.
  `zion/ui/financeiro.py`: aba "Curva ABC" (mesmo período dos filtros, com
  exportação CSV). `zion/hardware/printer.py`: o cupom mostra pontos
  ganhos/resgatados quando houver.
- Versão: `zion/__init__.py` `__version__ = "1.3.0"`. Testes: 128 passando
  (105 anteriores + 23 novos em `tests/test_fidelidade_promocoes.py`,
  incluindo o arquivo da capa: PNG 495x650).

## v1.4.0 — Sincronização com o mobile (Supabase + Cloudflare) (adicionado 2026-12-18)
Arquivos novos: `zion/sync.py`, `zion/ui/sincronizacao.py`,
`tests/test_sync.py`, `SYNC.md`, `sync/cloudflare-worker.js`,
`sync/supabase_schema.sql`. Sem mudança de assinatura nas funções
existentes (só ganchos de enfileiramento depois do commit em
`create/update/desativar` de produto/cliente, `adjust_stock`,
`import_products`, `create_sale` e `cancel_sale` — a sincronização
nunca pode quebrar a operação da loja).
- `zion/db.py`: tabelas novas `sync_queue(id, entidade, local_id,
  operacao, payload, status, tentativas, ultimo_erro, created_at,
  enviado_at)` e `sync_state(key, value)`; coluna `updated_at TEXT`
  em `products` e `customers` (CREATE + migração por `ALTER TABLE`
  em `init_db` para bancos antigos).
- `zion/config.py`: `DEFAULTS["sync"]` — `enabled=False`,
  `supabase_url=""`, `supabase_key=""` (chave **anon**, nunca a
  `service_role`), `cloudflare_worker_url=""`, `intervalo_minutos=15`.
- `zion/sync.py` (só stdlib — HTTP por `urllib`): `enfileirar`
  (deduplica atualização pendente da mesma entidade+id),
  `listar_pendentes`, `listar_fila`, `contar_pendentes`,
  `marcar_enviado`, `marcar_erro` (após 5 tentativas status `erro`),
  `payload_produto`, `payload_cliente`, `payload_venda`,
  `payload_estoque`, `SyncProvider` (interface: `push`, `pull`,
  `test_connection`), `MockSyncProvider` (memória, testes),
  `SupabaseSyncProvider` (PostgREST, upsert por `local_id`),
  `CloudflareSyncProvider` (mesma API pelo Worker, sem enviar a
  chave — o Worker a injeta), `get_sync_provider` (Worker >
  Supabase direto > None; desligado sem `enabled=True`),
  `aplicar_download` (última escrita vence por `updated_at` em
  produtos/clientes; vendas append-only — nunca sobrescritas;
  movimentos de estoque entram no histórico e ajustam o saldo),
  `get_sync_status` (status `desligado` / `nao_configurado` /
  `sincronizado` / `pendente` / `erro`), `sincronizar` (envia a fila
  em ordem, baixa mudanças desde a última sincronização; erro por
  item não aborta os demais).
- `zion/services.py`: ganchos de enfileiramento (ver acima) e
  `updated_at=agora()` em `create/update/desativar` de
  produto/cliente, `adjust_stock`, baixa/estorno de estoque em
  `create_sale`/`cancel_sale` e atualização por importação.
- `zion/ui/sincronizacao.py`: `SincronizacaoFrame` (menu
  "Sincronização", permissão `relatorio.ver`): status, pendentes,
  última sincronização, provedor, fila, botões "Sincronizar agora"
  (exige `config.alterar`) e "Testar conexão".
  `zion/ui/configuracoes.py`: aba "Sincronização".
  `zion.spec`: hiddenimports `zion.sync` e `zion.ui.sincronizacao`.
- Versão: `zion/__init__.py` `__version__ = "1.4.0"`. Testes: 155
  passando (128 anteriores + 25 novos em `tests/test_sync.py` + 2
  novos imports de UI em `tests/test_ui_smoke.py`).

## v1.4.1 — Correção do crash do .exe ao abrir (adicionado 2026-12-18)
Bug: no PC do usuário o `ZionSystem.exe` morria ao abrir com
``Failed to execute script 'main'`` — ``from escpos import printer``
levantava ``FileNotFoundError`` (arquivo de dados do python-escpos não
empacotado pelo PyInstaller) e o ``except ImportError`` não capturava
``OSError``.
- `zion/hardware/printer.py`: o import do escpos agora captura
  ``(ImportError, OSError)`` — um escpos ausente ou incompleto no .exe
  vira ``escpos_printer = None`` e o app cai para o `SystemPrinter`.
- `zion.spec`: empacota os arquivos de dados do escpos com
  `collect_data_files('escpos')` e acrescenta os hiddenimports
  `escpos`, `escpos.printer`, `escpos.capabilities`,
  `escpos.exceptions` e `escpos.magicencode`.
- `tests/test_exe_empacotamento.py`: regressão — simula o escpos
  quebrado (stub que levanta `FileNotFoundError`) e prova que o módulo
  carrega, a térmica USB cai para o `SystemPrinter` e o cupom é salvo.
- Versão: `zion/__init__.py` `__version__ = "1.4.1"`. Testes: 159
  passando (155 anteriores + 4 novos em `tests/test_exe_empacotamento.py`).
