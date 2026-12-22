import asyncio, logging, os, time
from .db import connect

def tick(con, now: float, step: int) -> None:
    """Moves every live order to the stage its age calls for. Never touches finished orders."""
    with con:
        con.execute("""update orders set status = case
              when ? - created_at >= 4 * ? then 'DELIVERED'
              when ? - created_at >= 3 * ? then 'OUT_FOR_DELIVERY'
              when ? - created_at >= 2 * ? then 'PREPARING'
              when ? - created_at >= ? then 'ACCEPTED'
              else status end
            where status not in ('DELIVERED','CANCELLED')""", (now, step) * 4)

async def run() -> None:
    step = int(os.getenv("SIM_STEP_SECONDS", "30"))
    while True:
        try:
            con = connect()
            try:
                tick(con, time.time(), step)
            finally:
                con.close()
        except Exception:
            logging.exception("simulator tick failed")
        await asyncio.sleep(2)
