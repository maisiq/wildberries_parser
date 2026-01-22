from typing import Protocol


class Filter(Protocol):
    def is_filter(self, obj: dict) -> bool: ...


class LTRatingFilter:
    def __init__(self, lt_val: int | float):
        self.val = lt_val

    def is_filter(self, obj: dict) -> bool:
        cur = obj.get("reviewRating")
        if cur is None:
            raise KeyError("failed to find rating value in obj")
        return cur < self.val
