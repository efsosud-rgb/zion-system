# Sincronização do Zion System com o app mobile — Supabase + Cloudflare (grátis)

O PC da loja continua sendo a fonte principal e funciona **100% offline**.
A sincronização só copia os dados para a nuvem (e de volta) quando há
internet, para o app mobile ver o mesmo estoque, os mesmos produtos e as
mesmas vendas. Sem configuração, nada muda: o sistema segue local.

```
PC da loja (SQLite) ── fila local ──► Worker Cloudflare ──► Supabase
   PDV, estoque, clientes                     (proxy + cache)   (Postgres)
        ▲                                                            │
        └────────────── baixa as mudanças da nuvem ◄────────────────┘
```

## Como funciona (resumo)

1. **Fila local** (`sync_queue` no `zion.db`): toda criação/alteração de
   produto, cliente, venda e movimento de estoque entra na fila com
   status `pendente`. Sem internet, a fila só cresce — nada trava o PDV.
2. **Envio**: o botão **Sincronizar agora** (tela Sincronização) envia a
   fila em ordem e marca cada item como `enviado` (ou `erro`, com até 5
   tentativas).
3. **Baixa**: depois do envio, o sistema busca as mudanças da nuvem
   desde a última sincronização e aplica no SQLite local.
4. **Conflito** (regra simples e documentada no código, `zion/sync.py`):
   - Produtos e clientes: **última escrita vence**, por `updated_at`.
   - Vendas: **nunca são sobrescritas** (append-only). Uma venda que já
     existe na loja é ignorada na baixa; uma venda nova vinda do mobile
     é inserida com itens e pagamentos, sem mexer no estoque local (o
     estoque é reconciliado pelos movimentos de estoque / contagem).
   - Movimentos de estoque: entram no histórico e ajustam o saldo.

## Passo 1 — Criar o projeto no Supabase (grátis)

1. Acesse https://supabase.com e crie uma conta (e-mail ou GitHub).
2. **New project** → nome: `zion-system` → senha do banco: anote num
   lugar seguro → região: **South America (São Paulo)** (mais perto da
   loja) → **Create new project**. Aguarde a criação (1 a 2 minutos).
3. No painel do projeto, anote:
   - **Project URL**: em *Settings → API* → `https://xyzcompany.supabase.co`
   - **anon public key**: na mesma tela, a chave `anon` / `public`
     (começa com `eyJ...`). É **essa** que vai no Zion.
   - ⚠️ **Nunca** use a chave `service_role` no aplicativo: ela ignora
     todas as regras de acesso e não pode ficar instalada no PC da loja
     nem no celular.

## Passo 2 — Criar as tabelas no Supabase (copiar e colar o SQL)

No painel do Supabase: **SQL Editor → New query**, cole o SQL abaixo
(também está em `sync/supabase_schema.sql`) e clique em **Run**.

```sql
-- Tabelas do Zion System no Supabase.
-- `local_id` é o id do SQLite da loja: é ele que liga a nuvem ao PC.
-- `updated_at` decide conflitos (última escrita vence).

create table if not exists public.products (
  id uuid primary key default gen_random_uuid(),
  local_id bigint unique not null,
  name text not null,
  barcode text,
  category text,
  unit text,
  cost_price numeric default 0,
  sale_price numeric default 0,
  stock numeric default 0,
  min_stock numeric default 0,
  bulk boolean default false,
  active boolean default true,
  updated_at timestamptz not null default now()
);

create table if not exists public.customers (
  id uuid primary key default gen_random_uuid(),
  local_id bigint unique not null,
  name text not null,
  cpf_cnpj text,
  phone text,
  address text,
  credit_limit numeric default 0,
  active boolean default true,
  updated_at timestamptz not null default now()
);

create table if not exists public.sales (
  id uuid primary key default gen_random_uuid(),
  local_id bigint unique not null,
  customer_local_id bigint,
  total numeric default 0,
  discount numeric default 0,
  status text default 'concluida',
  created_at timestamptz default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.sale_items (
  id uuid primary key default gen_random_uuid(),
  sale_local_id bigint not null,
  product_local_id bigint not null,
  qty numeric not null,
  unit_price numeric default 0,
  total numeric default 0,
  unique (sale_local_id, product_local_id)
);

create table if not exists public.sale_payments (
  id uuid primary key default gen_random_uuid(),
  sale_local_id bigint not null,
  method text not null,
  amount numeric not null
);

create table if not exists public.stock_moves (
  id uuid primary key default gen_random_uuid(),
  product_local_id bigint not null,
  type text not null,
  qty numeric not null,
  reason text,
  created_at timestamptz default now()
);

-- Regras de acesso (RLS): com a chave anon, o app e o mobile leem e
-- escrevem nestas tabelas. É o modelo simples para a loja (um só
-- projeto, só os aparelhos da loja têm a URL + chave). Para restringir
-- por usuário depois, troque estas políticas por autenticação do
-- Supabase Auth — sem mudar o aplicativo da loja.
alter table public.products      enable row level security;
alter table public.customers     enable row level security;
alter table public.sales         enable row level security;
alter table public.sale_items    enable row level security;
alter table public.sale_payments enable row level security;
alter table public.stock_moves   enable row level security;

create policy "Acesso da loja" on public.products
  for all using (true) with check (true);
create policy "Acesso da loja" on public.customers
  for all using (true) with check (true);
create policy "Acesso da loja" on public.sales
  for all using (true) with check (true);
create policy "Acesso da loja" on public.sale_items
  for all using (true) with check (true);
create policy "Acesso da loja" on public.sale_payments
  for all using (true) with check (true);
create policy "Acesso da loja" on public.stock_moves
  for all using (true) with check (true);
```

## Passo 3 — Criar o Worker Cloudflare (grátis, opcional mas recomendado)

O Worker fica entre o app e o Supabase: ele injeta a chave anon (que
então **não fica** no aplicativo da loja) e faz cache das leituras por
60 segundos. Sem ele, o app fala direto com o Supabase — funciona, mas
a chave fica no PC.

1. Acesse https://dash.cloudflare.com → **Workers & Pages → Create →
   Worker** (ou instale o Wrangler: `npm install -g wrangler` e
   `wrangler login`).
2. Nome do Worker: `zion-sync` → **Deploy**.
3. Cole o conteúdo de `sync/cloudflare-worker.js` no editor do Worker
   (botão **Edit code**) → **Save and deploy**.
4. Configure os segredos (nunca no código):
   - No painel: **Settings → Variables → Add variable** (marque
     **Encrypt**): `SUPABASE_URL` = a URL do projeto e
     `SUPABASE_ANON_KEY` = a chave anon.
   - Ou por linha de comando: `wrangler secret put SUPABASE_URL` e
     `wrangler secret put SUPABASE_ANON_KEY`.
5. Anote a URL do Worker, ex.:
   `https://zion-sync.seu-usuario.workers.dev`.

> Sem Worker: pule este passo e configure só Supabase no passo 4.

## Passo 4 — Configurar no Zion System

No PC da loja, abra o Zion → **Configurações → Sincronização** e
preencha:

| Campo | O que colocar |
|---|---|
| Sincronização ligada | `True` |
| URL do projeto Supabase | `https://xyzcompany.supabase.co` |
| Chave anon do Supabase | a chave `anon` (só se **não** usar o Worker) |
| URL do Worker Cloudflare | `https://zion-sync.seu-usuario.workers.dev` (se criou o Worker) |
| Intervalo da sincronização automática | `15` (minutos; hoje só informativo — a sincronização é manual pelo botão) |

Clique em **Salvar configurações**.

> Com o Worker preenchido, a chave anon pode ficar em branco no app:
> é o Worker quem a injeta. Sem Worker, a chave anon é obrigatória.

## Passo 5 — Testar

1. No menu, abra **Sincronização**: o status deve mostrar
   `Sincronizado` ou `Pendente (N itens)` e o provedor
   (`supabase` ou `cloudflare`).
2. Clique em **Testar conexão**: deve responder
   "Conexão com o Supabase OK." Se der erro de chave (401/403),
   confira a chave anon; se der "tabela não encontrada" (404), rode
   o SQL do passo 2 de novo.
3. Faça uma venda de teste no PDV e clique em **Sincronizar agora**:
   o contador de pendentes zera e a venda aparece na tabela
   `sales` do Supabase (**Table Editor** no painel).
4. No mobile, cadastre/edite um produto e sincronize por lá: na
   próxima sincronização do PC, o produto aparece (ou é atualizado)
   na loja.

## Limites do plano gratuito (dez/2026 — confira na página de preços)

| Serviço | Limite gratuito |
|---|---|
| Supabase (free) | 500 MB de banco, 50 mil usuários ativos/mês, 2 GB de transferência/mês, pausa após 1 semana sem uso (o projeto "dorme" e volta sozinho ao acessar — a primeira sincronização depois da pausa pode demorar alguns segundos) |
| Cloudflare Workers (free) | 100 mil requisições/dia, 10 ms de CPU por requisição |

Para uma loja com um caixa e um celular, esses limites sobram: cada
venda gera poucas requisições. Se o projeto Supabase pausar por falta
de uso, basta abrir o painel dele (ou sincronizar) que ele reativa.

## O que a sincronização NÃO faz (limites honestos)

- **Não é tempo real**: a sincronização é manual (botão) — não há
  push instantâneo. O campo de intervalo é a base para uma futura
  sincronização automática em segundo plano.
- **Não resolve conflito de estoque fino**: se o mesmo produto for
  vendido no PC e no celular sem sincronizar entre as vendas, o
  estoque pode divergir; a próxima sincronização aplica os movimentos
  na ordem e o saldo final é a soma deles — confira o estoque baixo
  na tela de Estoque e faça a contagem quando necessário.
- **Não sincroniza tudo**: vão para a nuvem produtos, clientes,
  vendas (com itens e pagamentos) e movimentos de estoque. Não vão:
  usuários e PINs (ficam só no PC), financeiro (DRE/contas),
  fidelidade/promoções, NFC-e e logs. O financeiro continua sendo
  conferido no PC da loja.
- **Segurança**: a chave anon + as políticas "Acesso da loja" permitem
  ler/escrever com URL + chave. Guarde a URL e a chave como guardaria
  a senha do Wi-Fi da loja; para acesso por usuário/senha, o próximo
  passo é o Supabase Auth (não incluído nesta versão).
- **Sem configuração, nada muda**: com a sincronização desligada o
  sistema é o mesmo de antes — local, offline, sem nenhuma chamada
  de rede.
