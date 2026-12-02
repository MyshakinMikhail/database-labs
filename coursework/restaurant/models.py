from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Key = Annotated[int, Field(gt=0, le=2147483647)]
Money = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Guest(Input):
    full_name: Name
    phone: Annotated[str, Field(pattern=r"^\+[1-9][0-9]{7,14}$")]


class Table(Input):
    table_number: Key
    seats: int = Field(ge=1, le=20)


class Staff(Input):
    full_name: Name
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    role: Literal["waiter", "manager"]


class Category(Input):
    name: Name


class MenuItem(Input):
    category_id: Key
    name: Name
    price: Money
    is_available: bool = True


class Slot(Input):
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    party_size: int = Field(ge=1, le=20)

    @model_validator(mode="after")
    def chronological(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("Конец брони должен быть позже начала")
        return self


class Availability(Slot):
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class Booking(Slot):
    guest_id: Key
    table_id: Key


class AutoBooking(Slot):
    guest: Guest


class Line(Input):
    menu_item_id: Key
    quantity: int = Field(ge=1, le=1000)


class Ticket(Input):
    staff_id: Key
    table_id: Key
    reservation_id: Key | None = None
    items: list[Line] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def distinct_dishes(self):
        if len({i.menu_item_id for i in self.items}) != len(self.items):
            raise ValueError("Объедините повторяющиеся блюда в одну позицию")
        return self


class Quantity(Input):
    quantity: int = Field(ge=0, le=1000)


class Payment(Input):
    amount: Money
    method: Literal["cash", "card"]
    request_id: UUID = Field(description="Один UUID на платёж, включая повторные запросы")
    close: bool = Field(default=False, description="Отклонить платёж, если после него останется долг")
