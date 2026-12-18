-- Tabelas do Zion System no Supabase (ver SYNC.md para o passo a passo).
-- `local_id` é o id do SQLite da loja; `updated_at` decide conflitos
-- (última escrita vence para produtos/clientes; vendas são append-only).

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
-- escrevem nestas tabelas. Modelo simples para a loja; para restringir
-- por usuário, use o Supabase Auth no lugar destas políticas.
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
