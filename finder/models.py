"""Data models for open house listings."""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class OpenHouse:
    """Represents a single open house event."""

    address: str
    city: str
    state: str
    zip_code: str
    price: int
    beds: int
    baths: float
    sqft: int
    property_type: str
    open_house_start: datetime | None
    open_house_end: datetime | None
    listing_url: str
    source: str
    mls_id: str = ""
    year_built: int = 0
    lot_size: str = ""
    photos: list[str] = field(default_factory=list)

    @property
    def full_address(self) -> str:
        return f"{self.address}, {self.city}, {self.state} {self.zip_code}"

    @property
    def open_house_display(self) -> str:
        if not self.open_house_start:
            return "TBD"
        start = self.open_house_start.strftime("%a %b %d, %I:%M%p")
        end = self.open_house_end.strftime("%I:%M%p") if self.open_house_end else ""
        return f"{start} - {end}" if end else start

    @property
    def price_display(self) -> str:
        if self.price >= 1_000_000:
            return f"${self.price / 1_000_000:.2f}M"
        return f"${self.price:,}"

    @property
    def beds_baths_display(self) -> str:
        baths = int(self.baths) if self.baths == int(self.baths) else self.baths
        return f"{self.beds}bd / {baths}ba"

    @property
    def sqft_display(self) -> str:
        return f"{self.sqft:,} sqft" if self.sqft else "N/A"
