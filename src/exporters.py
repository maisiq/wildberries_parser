from typing import Generator, Protocol

import openpyxl
from openpyxl.styles import Alignment, Font

from models import Product


class Exporter(Protocol):
    def export(self) -> Generator[None, Product, None]: ...


class FileExporter(Exporter, Protocol):
    path: str

    def __init__(self, path: str) -> None:
        self.path = path


class ExcelExporter(FileExporter):
    def export(self) -> Generator[None, Product, None]:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Products"

        headers = [
            "Ссылка", "Артикул", "Название", "Цена", "Описание",
            "Изображения", "Характеристики", "Продавец", "Ссылка на продавца",
            "Размеры", "Остатки", "Рейтинг", "Количество отзывов",
        ]

        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.font = Font(bold=True)
            cell.alignment = Alignment(horizontal='center')

        column_widths = {
            'A': 40, 'B': 15, 'C': 30, 'D': 15, 'E': 50,
            'F': 40, 'G': 50, 'H': 20, 'I': 40, 'J': 20,
            'K': 10, 'L': 10, 'M': 15,
        }

        for col, width in column_widths.items():
            ws.column_dimensions[col].width = width

        batch_size = 10
        products_to_write: list[Product] = []

        row_num = 2

        def write_to_sheet():
            nonlocal products_to_write, row_num

            for product in products_to_write:
                details = "\n".join(f"{k}: {v}" for k, v in product.details.items())

                ws.cell(row=row_num, column=1, value=product.link)
                ws.cell(row=row_num, column=2, value=product.article)
                ws.cell(row=row_num, column=3, value=product.name)
                ws.cell(row=row_num, column=4, value=product.price)
                ws.cell(row=row_num, column=5, value=product.description)
                ws.cell(row=row_num, column=6, value="; ".join(product.images))
                ws.cell(row=row_num, column=7, value=details)
                ws.cell(row=row_num, column=8, value=product.seller_name)
                ws.cell(row=row_num, column=9, value=product.seller_link)
                ws.cell(row=row_num, column=10, value="; ".join(product.sizes))
                ws.cell(row=row_num, column=11, value=product.leftovers)
                ws.cell(row=row_num, column=12, value=product.rating)
                ws.cell(row=row_num, column=13, value=product.reviews_count)
                row_num += 1

            products_to_write = []
        try:
            while True:
                p = yield
                if p is None:
                    write_to_sheet()
                    break

                products_to_write.append(p)  # TODO: (refactor): yield products batch
                if len(products_to_write) < batch_size:
                    continue

                write_to_sheet()
                wb.save(self.path)

        except GeneratorExit:
            pass
        finally:
            print("Saving to the file")
            wb.save(self.path)
