from typing import List, Literal, Optional

from ninja import Schema

from common.enums import SalesChannel
from common.schemas import NonEmptyStr


class UcRefIn(Schema):
    uc_ref: NonEmptyStr


class ZohoContactOut(Schema):
    name: str
    email: Optional[str]
    phone: Optional[str]


class ZohoDetailsOut(Schema):
    """The Zoho deal behind a UC Ref, used to prefill holds and bookings (fields.html I1)."""
    uc_ref: str
    deal_name: str
    channel: Literal[SalesChannel.B2B, SalesChannel.B2C]  # a deal is either B2B or B2C
    agency: Optional[str]
    agent: Optional[str]
    contacts: List[ZohoContactOut]
