-- Artisan Market Linkage App: database schema (CLAUDE.md section 5).
-- Paste the whole file into Supabase -> SQL Editor -> Run.
-- Safe to re-run: uses IF NOT EXISTS / ON CONFLICT / DROP POLICY IF EXISTS.

-- ------------------------------------------------------------------ users
create table if not exists public.users (
    id             uuid primary key default gen_random_uuid(),
    name           text not null,
    role           text not null check (role in ('seller', 'buyer')),
    preferred_lang text not null default 'en',
    created_at     timestamptz not null default now()
);

-- --------------------------------------------------------------- products
create table if not exists public.products (
    id                  uuid primary key default gen_random_uuid(),
    seller_id           uuid not null references public.users(id) on delete cascade,
    status              text not null default 'draft' check (status in ('draft', 'published')),
    image_url           text,
    attributes          jsonb,
    artisan_facts       jsonb,
    listing             jsonb,
    verification        jsonb,
    list_price          numeric check (list_price is null or list_price >= 0),
    floor_price         numeric check (floor_price is null or floor_price >= 0),
    max_discount_pct    numeric not null default 0 check (max_discount_pct between 0 and 100),
    bulk_tiers          jsonb not null default '[]'::jsonb,
    allow_customization boolean not null default false,
    delivery_days       text,
    created_at          timestamptz not null default now(),
    constraint floor_not_above_list check (
        floor_price is null or list_price is null or floor_price <= list_price
    )
);
create index if not exists products_seller_idx on public.products (seller_id);
create index if not exists products_status_idx on public.products (status);

-- ---------------------------------------------------------- conversations
create table if not exists public.conversations (
    id         uuid primary key default gen_random_uuid(),
    product_id uuid not null references public.products(id) on delete cascade,
    buyer_id   uuid not null references public.users(id) on delete cascade,
    seller_id  uuid not null references public.users(id) on delete cascade,
    state      jsonb not null default '{}'::jsonb,  -- negotiation memory
    created_at timestamptz not null default now()
);
create index if not exists conversations_product_idx on public.conversations (product_id);
create index if not exists conversations_buyer_idx on public.conversations (buyer_id);
create index if not exists conversations_seller_idx on public.conversations (seller_id);

-- --------------------------------------------------------------- messages
create table if not exists public.messages (
    id              uuid primary key default gen_random_uuid(),
    conversation_id uuid not null references public.conversations(id) on delete cascade,
    sender          text not null check (sender in ('buyer', 'seller')),
    original_text   text,
    original_lang   text,
    translated_text text,
    translated_lang text,
    intent          text,
    slots           jsonb,
    status          text not null default 'received'
                    check (status in ('received', 'draft_pending', 'sent', 'rejected')),
    draft_options   jsonb,
    policy_decision jsonb,
    created_at      timestamptz not null default now()
);
create index if not exists messages_conversation_idx on public.messages (conversation_id, created_at);
create index if not exists messages_status_idx on public.messages (status);

-- ----------------------------------------------------------------- orders
create table if not exists public.orders (
    id         uuid primary key default gen_random_uuid(),
    product_id uuid not null references public.products(id) on delete cascade,
    buyer_id   uuid not null references public.users(id) on delete cascade,
    qty        int not null check (qty > 0),
    unit_price numeric not null check (unit_price >= 0),
    status     text not null default 'placed',
    created_at timestamptz not null default now()
);
create index if not exists orders_product_idx on public.orders (product_id);
create index if not exists orders_buyer_idx on public.orders (buyer_id);

-- -------------------------------------------------------------- llm_calls
create table if not exists public.llm_calls (
    id            bigserial primary key,
    node          text not null,
    variant       text,
    provider      text,               -- gemini | groq | fake (migration 002)
    model         text,
    latency_ms    int check (latency_ms is null or latency_ms >= 0),
    input_tokens  int check (input_tokens is null or input_tokens >= 0),
    output_tokens int check (output_tokens is null or output_tokens >= 0),
    ok            boolean not null,
    error         text,
    created_at    timestamptz not null default now()
);
create index if not exists llm_calls_node_variant_idx on public.llm_calls (node, variant);

-- -------------------------------------------------- row level security
-- Only our backend (service-role key, which bypasses RLS) talks to the database.
-- Enabling RLS with no policies blocks direct access with the public anon key.
alter table public.users         enable row level security;
alter table public.products      enable row level security;
alter table public.conversations enable row level security;
alter table public.messages      enable row level security;
alter table public.orders        enable row level security;
alter table public.llm_calls     enable row level security;

-- ------------------------------------------------------ storage bucket
-- Public bucket: anyone can read images via their public URL; only the
-- backend (service-role key) uploads.
insert into storage.buckets (id, name, public)
values ('product-images', 'product-images', true)
on conflict (id) do update set public = true;

drop policy if exists "Public read product-images" on storage.objects;
create policy "Public read product-images"
    on storage.objects for select
    using (bucket_id = 'product-images');
