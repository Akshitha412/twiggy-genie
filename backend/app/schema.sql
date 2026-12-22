pragma foreign_keys = on;  -- also set on every connection
create table users (
  id text primary key,
  email text unique not null, password_hash text not null,
  diet text not null check (diet in ('veg','jain','eggetarian','nonveg')),
  allergens text not null default '[]',
  city text not null, address text not null, lat real not null, lng real not null,
  budget int check (budget > 0));
create table api_tokens (token_hash text primary key, user_id text not null references users, expires_at integer not null);
create table restaurants (
  id text primary key, name text not null, city text not null, cuisine text not null, description text,
  lat real not null, lng real not null, rating real not null,
  open_hours text not null, is_open integer not null, price_band int);
create table dishes (
  id text primary key, restaurant_id text not null references restaurants, name text not null,
  veg_type text not null check (veg_type in ('veg','egg','nonveg')), jain_friendly integer not null,
  spice_level int not null check (spice_level between 0 and 5), allergens text not null,
  price int not null, prep_minutes int not null, rating real not null);
create table carts (user_id text primary key references users, restaurant_id text not null references restaurants);
create table cart_items (
  user_id text not null references carts on delete cascade, dish_id text not null references dishes,
  qty int not null check (qty between 1 and 50), primary key (user_id, dish_id));
create table confirmations (
  id text primary key, user_id text not null references users, cart_hash text not null, total int not null,
  expires_at integer not null, used_at integer, second_step integer not null default 0);
create table orders (
  id text primary key, user_id text not null references users,
  restaurant_id text not null references restaurants, confirmation_id text unique not null references confirmations,
  items text not null, total int not null, address text not null,
  status text not null default 'PLACED'
    check (status in ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED')),
  created_at integer not null default (unixepoch()));
-- place_order, in one transaction, before inserting the order (stops double placement):
--   update confirmations set used_at = unixepoch()
--   where id = $1 and user_id = $2 and used_at is null and expires_at > unixepoch() returning *;
