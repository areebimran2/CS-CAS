from typing import Optional

from ninja import File, Form, Header, Router, UploadedFile

from common.access import requires
from common.enums import ImportModule
from import_export.schemas import ImportIn, ImportResultOut

router = Router(tags=['K1. Import'])


@router.post('/{module}/dry-run', response=ImportResultOut)
@requires('data.import')
def dry_run_import(request, module: ImportModule, file: File[UploadedFile], options: Form[ImportIn]):
    """
    Validates a CSV file without saving anything, and returns each invalid row with its error code and a suggested
    fix. Season imports are blocked when a season overlaps another.
    """


@router.post('/{module}/dry-run/errors')
@requires('data.import')
def download_import_errors(request, module: ImportModule, file: File[UploadedFile], options: Form[ImportIn]):
    """
    Validates a CSV file like the dry run, and downloads the invalid rows as a CSV with their row numbers, error codes
    and reasons (spec2 section 10: "error CSV with row numbers & reasons").
    """


@router.post('/{module}/commit', response=ImportResultOut)
@requires('data.import')
def commit_import(request, module: ImportModule, file: File[UploadedFile], options: Form[ImportIn],
                  idempotency_key: Optional[str] = Header(default=None, alias='Idempotency-Key')):
    """
    Imports a CSV file in one transaction. With `error_policy=block_all` nothing is imported when any row is invalid;
    with `skip_invalid` the valid rows are. Repeating a request with the same `Idempotency-Key` returns the first
    result.
    """
