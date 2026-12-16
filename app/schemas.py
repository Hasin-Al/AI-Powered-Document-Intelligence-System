from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class PageData(StrictModel):
    number: int
    text: str = ""
    source: str
    sheet: str | None = None
    evidence: list[dict] = Field(default_factory=list)
    error: str | None = None


class Source(StrictModel):
    page: int
    quote: str
    cell: str | None = None


class LineItem(StrictModel):
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class InvoiceData(StrictModel):
    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    discount: Decimal | None = None
    shipping: Decimal | None = None
    line_items: list[LineItem] = Field(default_factory=list)
    sources: dict[str, Source] = Field(default_factory=dict)
    uncertain_fields: list[str] = Field(default_factory=list)


class Extraction(StrictModel):
    invoices: list[InvoiceData]


class Issue(StrictModel):
    code: str
    field: str
    message: str
    severity: Literal["error", "warning"] = "error"


class Correction(StrictModel):
    version: int = Field(ge=1)
    data: InvoiceData
    reason: str = Field(min_length=3, max_length=500)


class Comparison(StrictModel):
    left_id: str
    right_id: str
