-- Durable atomic three-leg PAPER journal for single-exchange Toman triangles.
-- Additive only: existing cross-exchange paper tables and rows are untouched.
create table if not exists private.paper_triangle_legs (
    execution_id text not null,
    leg_index smallint not null check (leg_index between 1 and 3),
    client_order_id text not null unique,
    symbol text not null,
    exchange text not null check (exchange in ('wallex','nobitex')),
    side text not null check (side in ('buy','sell')),
    quantity numeric not null check (quantity > 0),
    limit_price numeric not null check (limit_price > 0),
    filled_quantity numeric not null check (filled_quantity >= 0 and filled_quantity <= quantity),
    average_fill_price numeric not null check (average_fill_price >= 0),
    status text not null default 'open'
        check (status in ('open','partially_filled','filled','canceled')),
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (execution_id, leg_index)
);

create index if not exists ix_paper_triangle_legs_created
    on private.paper_triangle_legs(created_at, execution_id);

create table if not exists private.paper_triangle_execution_events (
    event_id bigserial primary key,
    execution_id text not null,
    event_type text not null check (event_type in (
        'paper_triangle_recorded',
        'paper_triangle_replayed',
        'paper_triangle_blocked'
    )),
    event_data jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);

create index if not exists ix_paper_triangle_execution_events
    on private.paper_triangle_execution_events(execution_id, event_id);

alter table private.paper_triangle_legs enable row level security;
alter table private.paper_triangle_execution_events enable row level security;

revoke all on table private.paper_triangle_legs from public, anon, authenticated;
revoke all on table private.paper_triangle_execution_events from public, anon, authenticated;
grant select, insert, update, delete on table private.paper_triangle_legs to service_role;
grant select, insert, update, delete on table private.paper_triangle_execution_events to service_role;
grant usage, select on sequence private.paper_triangle_execution_events_event_id_seq to service_role;
