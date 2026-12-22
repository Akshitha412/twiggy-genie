from math import asin, ceil, cos, radians, sin, sqrt

ROAD_FACTOR, KMPH = 1.3, 20

def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    h = (sin(radians(lat2 - lat1) / 2) ** 2
         + cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lng2 - lng1) / 2) ** 2)
    return 12742 * asin(sqrt(h))

def eta_minutes(prep: int, rest: tuple[float, float], user: tuple[float, float]) -> int:
    return ceil(prep + distance_km(*rest, *user) * ROAD_FACTOR / KMPH * 60)
