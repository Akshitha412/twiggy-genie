import hashlib, json, uuid
from dataclasses import dataclass
from .guardrails import LARGE_ORDER_RUPEES, cart_total
from .types import Line

TTL_SECONDS = 300

@dataclass(frozen=True)
class Confirmation:
    id: str
    user_id: str
    cart_hash: str
    total: int
    expires_at: float
    used_at: float | None = None
    second_step: bool = False

def hash_cart(restaurant_id: str, address: str, lines: list[Line]) -> str:
    items = sorted((l.dish.id, l.qty, l.dish.price) for l in lines)
    return hashlib.sha256(json.dumps([restaurant_id, address, items]).encode()).hexdigest()

def issue(user_id: str, restaurant_id: str, address: str, lines: list[Line], now: float,
          second_step: bool = False) -> Confirmation:
    return Confirmation(str(uuid.uuid4()), user_id, hash_cart(restaurant_id, address, lines),
                        cart_total(lines), now + TTL_SECONDS, None, second_step)

def verify(c: Confirmation | None, user_id: str, cart_hash: str, now: float) -> str:
    if c is None or c.user_id != user_id:
        return "INVALID"  # same answer for both, so ids can't be probed
    if c.used_at is not None:
        return "USED"
    if now >= c.expires_at:
        return "EXPIRED"
    if c.cart_hash != cart_hash:
        return "CART_CHANGED"
    if c.total > LARGE_ORDER_RUPEES and not c.second_step:
        return "NEEDS_SECOND_CONFIRMATION"
    return "OK"
