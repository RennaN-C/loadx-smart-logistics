import uuid
from typing import Literal

from pydantic import BaseModel, Field

SearchCategory = Literal[
    "order", "customer", "truck", "driver", "trip", "product", "planning", "loading"
]


class SearchResult(BaseModel):
    category: SearchCategory
    id: uuid.UUID
    title: str
    href: str = Field(
        pattern=r"^/(orders\?|contacts\?|trucks\?|trips/|products\?|planning/|loading/)"
    )


class SearchResponse(BaseModel):
    results: list[SearchResult]
