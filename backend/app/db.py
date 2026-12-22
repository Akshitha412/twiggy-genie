import json, os, sqlite3
from pathlib import Path

HERE = Path(__file__).parent

def connect() -> sqlite3.Connection:
    con = sqlite3.connect(os.getenv("DB_PATH", "twiggy.db"), check_same_thread=False, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("pragma foreign_keys = on")
    return con

def init() -> None:
    """Creates the schema and imports the dataset once. Safe to run on every start."""
    data = Path(os.getenv("DATA_DIR", HERE.parents[1] / "data"))
    con = connect()
    try:
        if not con.execute("select 1 from sqlite_master where name = 'users'").fetchone():
            con.executescript("begin;\n" + (HERE / "schema.sql").read_text() + "\ncommit;")
        # Extra limits stated in chat. Created on every start so existing volumes get it.
        con.execute("create table if not exists cart_restrictions (user_id text primary key "
                    "references users, diet text, allergens text not null)")
        if con.execute("select count(*) from dishes").fetchone()[0]:
            return
        with con:
            for name, cols in (
                ("restaurants", "id name city cuisine description lat lng rating open_hours is_open price_band"),
                ("dishes", "id restaurant_id name veg_type jain_friendly spice_level allergens price prep_minutes rating"),
            ):
                cols = cols.split()
                rows = json.loads((data / f"{name}.json").read_text(encoding="utf-8"))
                con.executemany(
                    f"insert into {name} ({','.join(cols)}) values ({','.join('?' * len(cols))})",
                    [[json.dumps(r[c]) if isinstance(r[c], list) else r[c] for c in cols] for r in rows],
                )
    finally:
        con.close()
