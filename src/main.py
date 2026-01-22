import asyncio
import logging

from exporters import ExcelExporter
from filters import LTRatingFilter
from pipeline import Pipeline


async def main():
    logging.basicConfig(level=logging.DEBUG)
    logger = logging.getLogger(__name__)

    exporter = ExcelExporter("data.xlsx")
    rating_filter = LTRatingFilter(4.5)

    query = "пальто из натуральной шерсти"
    max_deep = 0
    query_params = {
        "search": query,
        "sort": "popular",
        "priceU": "0;1000000",  # Стоимость от 0 до 10000 руб (в копейках).
        "f14177451": "15000203",  # Производитель: Россия // взято из url при ручном поиске
        "page": 1,
    }
    city = "Москва"

    p = Pipeline(logger, city, 5, 1, exporter)
    p.add_filter(rating_filter)

    await p.init()

    try:
        await p.run(query_params, max_deep)
    except Exception as e:
        raise e
    finally:
        await p.shutdown()


asyncio.run(main())
