from dataclasses import dataclass

@dataclass(frozen=True)
class Profile:
    diet: str  # veg | jain | eggetarian | nonveg
    allergens: tuple[str, ...]
    city: str
    budget: int | None = None

@dataclass(frozen=True)
class Dish:
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: tuple[str, ...]
    price: int
    prep_minutes: int
    rating: float

@dataclass(frozen=True)
class Restaurant:
    id: str
    name: str
    city: str
    cuisine: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool

@dataclass(frozen=True)
class Line:
    dish: Dish
    qty: int
