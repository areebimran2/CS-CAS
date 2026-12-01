from typing import List, Optional

from ninja import Schema
from pydantic import Field

from common.enums import ImportErrorPolicy, ImportModule

# -- Requests


class ImportIn(Schema):
    """Sent as form fields next to the CSV file. Auto-creating needs `catalogs.create` (fields.html K1)."""
    error_policy: ImportErrorPolicy = ImportErrorPolicy.BLOCK_ALL
    auto_create_categories: bool = Field(default=False, description='Create the cabin categories the file names')
    auto_create_amenities: bool = Field(default=False, description='Create the amenities the file names')
    auto_create_custom_costs: bool = Field(default=False, description='Create the custom costs the file names')


# -- Responses

class ImportRowErrorOut(Schema):
    row: int = Field(description='1 is the first row after the header')
    column: Optional[str]
    code: str = Field(description='e.g. VALIDATION_FAILED, SEASON_OVERLAP, DUPLICATE')
    message: str
    suggestion: Optional[str] = Field(description='e.g. the closest existing category name')


class ImportResultOut(Schema):
    """What a dry run would import, or what a commit imported."""
    module: ImportModule
    committed: bool
    rows_total: int
    rows_valid: int
    rows_invalid: int
    errors: List[ImportRowErrorOut]
    created: List[str] = Field(description='The catalogue records created by auto-create, e.g. "Amenity: Spa"')
