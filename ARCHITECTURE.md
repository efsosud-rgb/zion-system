# Zion System — Alinhamento à Arquitetura Z&E System

Padrão de referência: imagem `ARQUITETURA COMPLETA DE UMA APLICAÇÃO COM IA` (Z&E System).
O Zion **segue o padrão por adaptação, não por cópia literal**: é um ERP local,
offline, monousuário, para o PC da loja. Camadas de nuvem/LLM em tempo real
não se aplicam ao PDV — entram como módulos opcionais, desligados por padrão,
sem quebrar o funcionamento offline.

## Mapa camada a camada

| Camada Z&E | No Zion hoje | Status |
|---|---|---|
| Design & Prototipagem (Figma/Miro) | Telas definidas em `UI_SPEC.md`, paleta Garcia Rações em `zion/theme.py` | ✅ Segue — sem Figma, com especificação escrita |
| Usuário / Clientes — UI/UX | Login (com a capa do Chow Chow 3D em `zion/assets/capa_zion.png`), Dashboard, PDV, Cadastros, Estoque, Financeiro, Caixa, NFC-e, Fidelidade e promoções, Configurações em `zion/ui/` | ✅ Segue |
| Interface (UI/Frontend) | Tkinter (desktop local) em vez de React/Next.js/Streamlit — decisão do produto: PDV offline no balcão | ✅ Adaptado — mesma separação UI x regras |
| Backend, Orquestrador & Agentes | `zion/services.py` — regras de negócio puras, sem acoplamento com Tkinter; `main.py` só orquestra a inicialização | ✅ Segue — orquestrador local, sem LangChain no núcleo |
| Context Builder | `zion/config.py` + `zion/seed.py` — contexto da loja (empresa, hardware, dados demo) montado na inicialização | ✅ Adaptado |
| Conhecimento & Agentic RAG | Não há RAG no v1.0.0. Reservado: busca semântica sobre produtos/clientes seria um módulo opcional, com base local | ⏳ Futuro / opcional |
| Modelos de IA & Inferência (LLM/SLM) | Nenhum LLM no PDV. Reservado: copiloto local/offline (ex.: sugestão de reposição, classificação de produto) só com modelo local e sem enviar dados da loja | ⏳ Futuro / opcional |
| Ferramentas, MCP & APIs (Tools) | `zion/hardware/` — balança RS-232, impressora ESC/POS, TEF, NFC-e como provedores plugáveis (`get_scale`, `get_printer`, `get_tef_provider`, `get_nfce_provider`); `zion/sync.py` — sincronização com o mobile como provedor plugável (`SyncProvider`, `SupabaseSyncProvider`, `CloudflareSyncProvider`, `MockSyncProvider`, `get_sync_provider`) | ✅ Segue — padrão provider, igual a Tools/MCP |
| Segurança, Governança & Guardrails | PIN com `pbkdf2_hmac` em `zion/db.py`; RBAC com 4 papéis e 18 permissões em `zion/services.py` (`ROLE_PERMISSIONS`); `audit_log` em toda ação sensível; validação centralizada de entrada (`validar_produto`, `validar_cliente`, `validar_fornecedor`, `validar_usuario`, `validar_nfce_emissao`) — preços/estoque/limites nunca negativos, CPF/CNPJ com dígitos verificadores, e-mail válido, PIN de 4 a 8 dígitos; LGPD: dados só locais, sem envio externo | ✅ Segue — guardrail aqui é permissão + auditoria + validação + bloqueio de regra |
| Dados, Eventos & Memória | SQLite local (`zion/db.py`, FK on, `row_factory`); `stock_moves`, `finance_entries`, `audit_log` como eventos; `loyalty_moves` (pontos) e `promotions` como eventos de fidelidade/promoção; `sync_queue` como fila de eventos para a nuvem; backup em `backups/` | ✅ Segue — sem Redis/Kafka/Postgres no PC; o Postgres vive no Supabase (grátis) só como espelho para o mobile, e o SQLite continua sendo a fonte da loja |
| Observabilidade, Evals & Monitoramento (LLMOps) | `zion/observability.py` — log estruturado local (operação, usuário, duração, erro) em memória + `logs/zion.log` (JSON Lines, rotação 1 MB × 5) ao lado do banco; métricas locais em `resumo_metricas` (vendas/dia, tempo médio do PDV, erros por operação); tela "Logs e métricas" no app; operações principais de `services.py` medidas com o decorador `@observado` | ✅ Segue (v1.2.0) — sem rede, sem LLMOps em nuvem |
| Implantação, Infraestrutura & Cloud | PyInstaller (`zion.spec`, `--onefile --windowed`) em vez de Docker/K8s/Vercel — decisão do produto: um `.exe` para o PC da loja | ✅ Adaptado |
| Ciclo de CI/CD & Deployment | GitHub Actions em `.github/workflows/build-windows.yml` — testes + build do `.exe` + Release a cada push/tag | ✅ Segue |
| Segurança/Governança/Monitoramento em todas as camadas | Regra transversal: nenhuma camada chama hardware/rede sem passar por `services.py` + permissão + auditoria | ✅ Segue |

## Regras que o Zion já cumpre do padrão

1. **Separação de camadas:** UI (`zion/ui/`) nunca acessa o banco direto para regra de negócio — chama `services.py`. Hardware nunca é chamado pela UI — passa por `zion/hardware/` + `config.py`.
2. **Só stdlib no núcleo:** `db.py` e `services.py` usam só stdlib; `pyserial`/`python-escpos` são imports opcionais.
3. **Contrato de interfaces:** `CONTRACT.md` — não mudar assinaturas sem avisar.
4. **Código em pt-BR**, mensagens, docstrings e nomes.
5. **Testes antes de publicar:** `tests/test_core.py` + `tests/test_ui_smoke.py` + `tests/test_observabilidade_guardrails.py` + `tests/test_fidelidade_promocoes.py` + `tests/test_sync.py`, rodados no CI antes do build (155 testes na v1.4.0).
6. **Observabilidade e guardrails:** toda operação de `services.py` é medida (`@observado`) e registrada em `zion/observability.py`; cadastros e NFC-e passam por validação centralizada antes de gravar.

## O que NÃO entra no Zion (e por quê)

- **LLM em nuvem no PDV:** quebraria o offline e enviaria dados da loja (LGPD). IA, se entrar, será local e opcional.
- **Docker/Kubernetes/Postgres/Kafka:** sobrecarga para um PC de loja monousuário. O equivalente local é SQLite + backup + `.exe`.
- **React/Next.js no v1.0.0:** o PDV é Tkinter por ser desktop offline. Uma interface web seria um segundo frontend, não uma substituição.

## Próximos passos para fechar o alinhamento

1. ✅ **Observabilidade (concluído na v1.2.0):** `zion/observability.py` — log estruturado (operação, usuário, duração, erro) em memória + arquivo rotativo `logs/zion.log`, métricas locais (vendas/dia, tempo médio do PDV, erros por operação) e tela "Logs e métricas". Limite honesto: as métricas de tempo são da sessão atual (em memória); o histórico de durações fica só no arquivo de log.
2. ✅ **Guardrails de dados (concluído na v1.2.0):** validação centralizada em `services.py` estendida a cadastros (produtos, clientes, fornecedores, usuários — com CRUDs `create_*/update_*` que validam antes de gravar e são usados pela UI) e NFC-e (`validar_nfce_emissao`, chamado no PDV antes de emitir; CNPJ válido obrigatório só em produção). Ajuste de estoque não pode deixar o saldo negativo; lançamento financeiro exige categoria e descrição.
3. ✅ **Fidelidade, promoções e curva ABC (concluído na v1.3.0):** pontos por real gasto e resgate como desconto (`loyalty_moves`, saldo = soma dos movimentos; cancelamento estorna os pontos), promoções por produto/categoria com vigência aplicadas sozinhas no PDV (não contam no limite de 10% do desconto manual) e curva ABC por receita na aba do Financeiro. Capa do sistema em `zion/assets/capa_zion.png` (Chow Chow 3D, 495x650, com véu escuro embutido nas faixas de texto) como fundo do login.
4. ✅ **Sincronização com o mobile (concluído na v1.4.0):** `zion/sync.py` — fila local offline-first (`sync_queue`), provedores plugáveis Supabase (REST/PostgREST) e Worker Cloudflare gratuito (proxy + cache, injeta a chave), tela "Sincronização" e aba em Configurações; conflito documentado (última escrita vence por `updated_at` em produtos/clientes; vendas append-only). Sem configuração, o sistema segue 100% local/offline. Passo a passo em `SYNC.md`; SQL em `sync/supabase_schema.sql`; Worker em `sync/cloudflare-worker.js`.
5. **Módulo IA opcional (desligado por padrão):** `zion/ai/` — só sugestões locais (ex.: estoque baixo → sugestão de compra), sem LLM externo, sem mudar o fluxo do PDV.
