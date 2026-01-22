from dataclasses import dataclass


@dataclass
class Product:
    link: str
    article: str
    name: str
    price: str | int
    description: str
    images: list[str]
    details: dict[str, str]
    seller_name: str
    seller_link: str
    sizes: list[str]
    leftovers: int
    rating: str
    reviews_count: str
