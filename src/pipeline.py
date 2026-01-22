import asyncio
import json
import logging
from typing import AsyncGenerator, Generator
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    async_playwright,
)

from exporters import Exporter
from filters import Filter
from models import Product

BASE_URL = "https://www.wildberries.ru"
FROM_URL_KEY = "_from_url"


class Pipeline:
    """Wildberries pipeline.
    Args:
        tabs (int): How many parallel tabs will be openned for parcing.
            Value greater or equal to 1.
        between_products_delay (int): How long pipeline should wait to the next `tabs` requests.
            In seconds.
    """

    p: Playwright
    context: BrowserContext
    browser: Browser
    exporter_cls: Exporter
    wait_for_page: int
    city: str
    log: logging.Logger
    tabs: int
    filters: list[Filter] = []
    between_products_delay: int = 5

    def __init__(self, logger: logging.Logger, city: str, wait_for_page: int, tabs: int, exporter: Exporter):
        self.log = logger
        self.wait_for_page = wait_for_page
        self.city = city
        self.tabs = tabs
        self.exporter_cls = exporter

    async def run(self, query_params: dict, deep: int):
        """Main function to run pipeline

        Args:
            deep (int): how many pages pipeline should go through. Value must be greater or equal to 0.
                `deep` = 0 means no limit.
                One page usually contains 100 products.
        """

        if deep == 0:
            deep = 100000  # this deep should be enough for most of the time

        exporter = self.exporter_cls.export()
        next(exporter)

        product_gen = self._product_to_exporter(exporter)
        next(product_gen)

        product_data = self._get_product_data_from_url(product_gen)
        await anext(product_data)

        links_gen = self._links_from_product_list_gen(product_data)
        await anext(links_gen)

        await self._get_product_list_by_query(query_params, deep, links_gen)

    async def init(self):
        ctx = async_playwright()
        self.p = await ctx.start()

        self.browser = await self.p.chromium.launch(
            headless=False,
            args=[
                "--disable-blink-features=AutomationControlled",  # bypass anti-bot systems
            ],
        )
        ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

        self.context = await self.browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=ua,
            locale="ru-RU",
            timezone_id="Europe/Moscow",
            geolocation={"latitude": 55.7558, "longitude": 37.6173},  # Moscow
        )

    async def shutdown(self):
        if self.browser is not None:
            await self.browser.close()
        if self.p is not None:
            await self.p.stop()
        self.log.info("pipeline shutdown called")

    def add_filter(self, filter: Filter):
        self.filters.append(filter)

    async def _get_product_list_by_query(self, query_params: dict, deep: int, next: AsyncGenerator[None, list[dict]]):
        page = await self._new_page()

        search_url = BASE_URL + "/catalog/0/search.aspx?" + urlencode(query_params, quote_via=quote)
        await page.goto(search_url, wait_until="domcontentloaded")
        await asyncio.sleep(self.wait_for_page)

        # set desired city
        await self._set_city(page)

        def next_page_url(old_url: str, page) -> str:
            splitted = urlsplit(old_url)
            query = parse_qs(splitted.query)
            query["page"] = page

            new_url = (splitted.scheme, splitted.netloc, splitted.path,
                       urlencode(query, doseq=True, quote_via=quote), splitted.fragment)
            return urlunsplit(new_url)

        # get first page items and url request to api
        async with page.expect_request("**/__internal/u-search/exactmatch/ru/common/v18/search**") as req_info:
            # to be sure that new prices were applied
            await page.reload()

            api_request = await req_info.value
            url = api_request.url

            self.log.debug("getting data from first page using url (%s)", url)

            response = await api_request.response()
            data = await response.json()

            try:
                await next.asend(data["products"])
            except StopAsyncIteration:
                return

        for num_page in range(2, deep+1):
            url = next_page_url(url, num_page)

            self.log.debug("getting data from %d page using url (%s)", num_page, url)

            await page.goto(url)
            await page.wait_for_timeout(1000)

            # api requests need javascript runner
            # response contains html code with data as a text
            el = await page.query_selector("pre")
            raw_data = await el.text_content()

            data = json.loads(raw_data)

            try:
                await next.asend(data["products"])
            except StopAsyncIteration:
                break

        try:
            await next.asend(None)
        except StopAsyncIteration:
            return

    async def _links_from_product_list_gen(self, next: AsyncGenerator[None, str]) -> AsyncGenerator[None, list[dict]]:
        while products := (yield):
            for pd in products:
                product_id = pd["id"]
                url = BASE_URL + f"/catalog/{product_id}/detail.aspx"

                # apply all filters
                for filter in self.filters:
                    if filter.is_filter(pd):
                        self.log.debug("skipping link (%s) by filter: %s", url, filter.__class__.__name__)
                        break
                else:
                    self.log.debug("parsing link: %s", url)
                    await next.asend(url)

    async def _get_product_data_from_url(self, next: Generator[None, dict, None]) -> AsyncGenerator[None, dict]:
        link_list = []
        pages = [await self._new_page() for _ in range(self.tabs)]

        while link := (yield):
            link_list.append(link)  # TODO: (refactor): yield links batch
            if len(link_list) < self.tabs:
                continue

            tasks = []
            for page, link in zip(pages, link_list):
                tasks.append(self._get_product_data_from_api(page, link))

            results = await asyncio.gather(*tasks)
            for data in results:
                next.send(data)
            link_list = []

            await asyncio.sleep(self.between_products_delay)

        # if len(links) < self.tabs and no more links
        for link in link_list:
            data = await self._get_product_data_from_api(pages[0], link)
            next.send(data)

        try:
            next.send(None)
        except StopIteration:
            return

    async def _get_product_data_from_api(self, page: Page, link: str) -> dict:
        async with page.expect_request("https://basket-**/info/ru/card.json") as card:
            async with page.expect_request("**/__internal/u-card/cards/v*/detail**") as detail:
                await page.bring_to_front()
                await page.goto(link, wait_until="domcontentloaded")
                req = await card.value
                resp = await req.response()
                data = await resp.json()

                # this url helps with image links
                data[FROM_URL_KEY] = req.url

                detail_req = await detail.value
                detail_resp = await detail_req.response()
                detail_data = await detail_resp.json()
                detail_product_data = detail_data["products"][0]

                data["sizes"] = detail_product_data["sizes"]
                data["rating"] = detail_product_data["reviewRating"]
                data["feedbacks"] = detail_product_data["feedbacks"]
                data["quantity"] = detail_product_data["totalQuantity"]
                data["supplier"] = detail_product_data["supplier"]
                data["supplier_id"] = str(detail_product_data["supplierId"])

                return data

    def _product_to_exporter(self, exporter: Generator[None, Product, None]) -> Generator[None, str, None]:
        while data := (yield):
            product = self._create_product_from_data(data)
            exporter.send(product)
        try:
            exporter.send(None)
        except StopIteration:
            return

    def _create_product_from_data(self, data: dict) -> Product:
        article = data["nm_id"]
        name = data["imt_name"]
        description = data.get("description") or "---"
        url: str = data[FROM_URL_KEY]
        base_url = url.removesuffix("info/ru/card.json")

        images = [
            base_url + f"images/big/{num}.webp"
            for num in range(1, data["media"]["photo_count"]+1)
        ]

        price = ""
        sizes = []
        for var in data["sizes"]:
            sizes.append(var["name"])

            if not price:
                prices = var.get("price")
                if prices is not None:
                    price = prices["product"]

        rating = data.get("rating") or "---"
        reviews_count = data.get("feedbacks") or 0

        details = {}
        for d in data["options"]:
            details[d["name"]] = d["value"]

        seller_name = data["supplier"]

        seller_link = "https://www.wildberries.ru/seller/" + data["supplier_id"]
        leftovers = data["quantity"]

        return Product(
            link=BASE_URL + f"/catalog/{article}/detail.aspx",
            name=name,
            price=int(price) / 100,
            rating=rating,
            article=article,
            description=description,
            details=details,
            seller_link=seller_link,
            seller_name=seller_name,
            images=images,
            leftovers=leftovers,
            reviews_count=reviews_count,
            sizes=sizes,
        )

    async def _new_page(self) -> Page:
        if self.context is None:
            raise RuntimeError("init pipeline first")
        return await self.context.new_page()

    async def _set_city(self, page: Page):
        # choose delivery point popup
        await page.click('[data-testid="geo-delivery-points-popup-open"]')
        await page.wait_for_timeout(3000)

        # type city in search form
        search_input = page.locator('[data-testid="map-search-input"]')
        await search_input.click()
        await search_input.fill(self.city)
        await page.wait_for_timeout(1000)

        await search_input.press("Enter")
        await page.wait_for_timeout(1500)

        # choose first delivery point in the list
        await page.click("div.address-item")
        await page.wait_for_timeout(1000)

        # click "Заберу отсюда" button
        await page.click("button.details-self__btn")
        await page.wait_for_timeout(1000)
