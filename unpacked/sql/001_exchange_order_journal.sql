-- Durable exchange-order journal for Wallex/Nobitex.
-- Apply once in the Supabase SQL Editor. No exchange API calls are made.
create schema if not exists private;

create table if not exists private.exchange_orders (
    exchange text not null check (exchange in ('wallex','nobitex')),
    client_order_id text not null,
    exchange_order_id text,
    symbol text not null,
    side text not null check (side in ('buy','sell')),
    expected_quantity double precision not null check (expected_quantity > 0),
    limit_price double precision not null check (limit_price > 0),
    filled_quantity double precision not null default 0
        check (filled_quantity >= 0 and filled_quantity <= expected_quantity + 1e-9),
    remaining_quantity double precision not null check (remaining_quantity >= 0),
    average_fill_price double precision,
    fee double precision,
    state text not null,
    decision text not null,
    last_reason text not null,
    created_at timestamptz not null,
    updated_at timestamptz not null,
    primary key (exchange, client_order_id)
);

create unique index if not exists ux_exchange_order_id
    on private.exchange_orders(exchange, exchange_order_id)
    where exchange_order_id is not null;

create index if not exists ix_exchange_orders_unresolved
    on private.exchange_orders(created_at, exchange, client_order_id)
    where state not in ('filled','canceled');

create table if not exists private.exchange_order_events (
    event_id bigserial primary key,
    exchange text not null,
    client_order_id text not null,
    event_type text not null,
    event_json jsonb not null,
    created_at timestamptz not null,
    constraint fk_exchange_order_events_order
        foreign key (exchange, client_order_id)
        references private.exchange_orders(exchange, client_order_id)
        on delete cascade
);

create index if not exists ix_exchange_order_events
    on private.exchange_order_events(exchange, client_order_id, event_id);

alter table private.exchange_orders enable row level security;
alter table private.exchange_order_events enable row level security;

revoke all on schema private from public, anon, authenticated;
revoke all on all tables in schema private from public, anon, authenticated;
grant usage on schema private to service_role;
grant select, insert, update, delete on all tables in schema private to service_role;
grant usage, select on all sequences in schema private to service_role;

alter default privileges in schema private
    grant select, insert, update, delete on tables to service_role;
alter default privileges in schema private
    grant usage, select on sequences to service_role;
