import psycopg
from django.apps import apps
from django.db import IntegrityError
from django.db.models import CheckConstraint, F, Q, UniqueConstraint
from django.http import Http404
from ninja.errors import AuthenticationError, HttpError, ValidationError

from common.schemas import ErrorModel


class APIBaseError(HttpError):
    """
    Base class for all custom API errors.
    Ensures consistency of the error model across the application.
    Supports extra parameters for flexibility.
    """
    type = "BASE_ERROR"
    title = "An error occurred"
    status = 500

    def __init__(self, title=None, status=None, detail=None, instance=None, errors=None):
        self.title = title or self.title
        self.status = status or self.status
        self.detail = detail or self.title
        self.instance = instance
        self.errors = errors
        super().__init__(status_code=self.status, message=self.title)

    def to_dict(self):
        return {
            "type": self.type,
            "title": self.title,
            "status": self.status,
            "detail": self.detail,
            "instance": self.instance,
            "errors": self.errors or [],
        }

class SeasonOverlapError(APIBaseError):
    type = "SEASON_OVERLAP"
    title = "Seasons may not overlap"
    status = 409

class SailingOverlapError(APIBaseError):
    type = "SAILING_OVERLAP"
    title = "This ship already has a sailing on these dates"
    status = 409

class CabinAlreadyBookedError(APIBaseError):
    type = "CABIN_ALREADY_BOOKED"
    title = "Cabin already booked"
    status = 409

class ActiveHoldExistsError(APIBaseError):
    type = "HOLD_EXISTS"
    title = "Cabin is held by someone else"
    status = 409

class FXRatesStaleError(APIBaseError):
    type = "FX_STALE"
    title = "Live exchange rates are out of date"
    status = 409

class FXRateMissingError(APIBaseError):
    """No rate the FX mode allows exists for a currency pair a price needs; `errors` names each missing pair."""
    type = "FX_RATE_MISSING"
    title = "No exchange rate for a currency pair"
    status = 409

class NotAuthenticatedError(APIBaseError):
    type = "NOT_AUTHENTICATED"
    title = "Authentication required"
    status = 401

class PermissionDeniedError(APIBaseError):
    type = "PERMISSION_DENIED"
    title = "Permission denied"
    status = 403

class ValidationFailedError(APIBaseError):
    """A request that is well-formed but breaks a business rule. `errors` names each offending field."""
    type = "VALIDATION_FAILED"
    title = "Validation failed"
    status = 422

class DuplicateError(APIBaseError):
    """Raised automatically when a save breaks a unique constraint (see APIErrorManager.handle_integrity_errors)."""
    type = "DUPLICATE"
    title = "Already exists"
    status = 409

class InUseError(APIBaseError):
    """A record that other records still refer to can't be deleted; archive it instead."""
    type = "IN_USE"
    title = "Still in use"
    status = 409

class ShipArchivedError(APIBaseError):
    type = "SHIP_ARCHIVED"
    title = "Ship is archived"
    status = 409

class RateLimitedError(APIBaseError):
    type = "RATE_LIMITED"
    title = "Too many attempts"
    status = 429

class IdempotentReplayError(APIBaseError):
    type = "IDEMPOTENT_REPLAY"
    title = "Request already processed"
    status = 409

class NotFoundError(APIBaseError):
    """Raised automatically for get_object_or_404 and unknown ids (see APIErrorManager.handle_not_found)."""
    type = "NOT_FOUND"
    title = "Not found"
    status = 404

class PushNotConfiguredError(APIBaseError):
    """The server has no VAPID keys, so browsers can't subscribe to push notifications (email still works)."""
    type = "PUSH_NOT_CONFIGURED"
    title = "Browser push notifications aren't set up on this server"
    status = 503


class UpstreamError(APIBaseError):
    """An external service (Google Places, Zoho, XE) failed or is unreachable."""
    type = "UPSTREAM_UNAVAILABLE"
    title = "An external service is unavailable"
    status = 502

# -- Sign-in and two-factor verification

class InvalidCredentialsError(APIBaseError):
    type = "INVALID_CREDENTIALS"
    title = "Invalid email or password"
    status = 401

class VerificationFailedError(APIBaseError):
    """A one-time passcode, reset token or verification context that is wrong, used or expired."""
    type = "VERIFICATION_FAILED"
    title = "Verification failed"
    status = 401

class VerificationStepError(APIBaseError):
    """A step of a multi-step verification (e.g. changing the phone number) was called before the earlier step."""
    type = "VERIFICATION_STEP_MISSING"
    title = "Complete the earlier verification step first"
    status = 409

class TwoFactorSetupError(APIBaseError):
    """The user's two-factor method or device doesn't allow the requested setup."""
    type = "TWO_FACTOR_SETUP"
    title = "Two-factor setup not possible"
    status = 409

# -- Cabin maps and selling

class CabinMapNotDraftError(APIBaseError):
    type = "MAP_NOT_DRAFT"
    title = "Only draft cabin maps can be changed or deleted"
    status = 409

class HoldNotActiveError(APIBaseError):
    type = "HOLD_NOT_ACTIVE"
    title = "The hold is no longer active"
    status = 409

class HoldExtensionLimitError(APIBaseError):
    type = "EXTENSION_LIMIT_REACHED"
    title = "The hold can't be extended again"
    status = 409

class ReleaseRequestDecidedError(APIBaseError):
    type = "RELEASE_REQUEST_DECIDED"
    title = "The release request has already been approved or denied"
    status = 409

class BookingCancelledError(APIBaseError):
    type = "BOOKING_CANCELLED"
    title = "The booking is already cancelled"
    status = 409

class DiscountEndedError(APIBaseError):
    type = "DISCOUNT_ENDED"
    title = "The discount has ended or been cancelled"
    status = 409


class DiscountActiveError(APIBaseError):
    """A running discount's terms can't change under prices already quoted; only its name and end can."""
    type = "DISCOUNT_ACTIVE"
    title = "The discount is running"
    status = 409

class CabinUnpricedError(APIBaseError):
    """A price snapshot was asked for a cabin that has no bulk set or override on the sailing."""
    type = "CABIN_UNPRICED"
    title = "The cabin has no price on this sailing"
    status = 409


# -- Real-time updates
class EventsExpiredError(APIBaseError):
    """Some events after the one asked for are no longer kept, so the client reloads what it shows instead."""
    type = "EVENTS_EXPIRED"
    title = "The events since then are no longer kept"
    status = 410


class LockedError(APIBaseError):
    type = "LOCKED"
    title = "Someone else is editing this"
    status = 409


class LockLostError(APIBaseError):
    """The lock the heartbeat is for expired, or was overridden."""
    type = "LOCK_LOST"
    title = "You no longer hold the lock"
    status = 409


# A database constraint that two simultaneous requests could both pass the service's checks for, mapped to the error
# it stands for. APIErrorManager.handle_integrity_errors uses it.
CONSTRAINT_ERRORS = {
    'seasons_no_overlap': SeasonOverlapError,
    'sailings_no_overlap_per_ship': SailingOverlapError,
    'uidx_holds_active': ActiveHoldExistsError,
    'uidx_bookings_active': CabinAlreadyBookedError,
}

class APIErrorManager:
    def __init__(self, api):
        self.api = api
        self.register_handlers()

    def register_handlers(self):
        self.api.add_exception_handler(APIBaseError, self.handle_api_errors)
        self.api.add_exception_handler(ValidationError, self.handle_validation_errors)
        # ninja raises this when a protected endpoint is called without an access token
        self.api.add_exception_handler(AuthenticationError, self.handle_missing_credentials)
        self.api.add_exception_handler(IntegrityError, self.handle_integrity_errors)
        self.api.add_exception_handler(Http404, self.handle_not_found)

    def handle_api_errors(self, request, exc: APIBaseError):
        error_model = ErrorModel(**exc.to_dict())
        error_model.instance = request.path
        return self.api.create_response(request, error_model, status=exc.status)

    # Override for ValidationError to provide detailed error information
    def handle_validation_errors(self, request, exc: ValidationError):
        error_model = ErrorModel(
            type=ValidationFailedError.type,
            title=ValidationFailedError.title,
            status=422,
            detail="One or more validation errors occurred.",
            instance=request.path,
            errors=exc.errors
        )

        return self.api.create_response(request, error_model, status=422)

    def handle_not_found(self, request, exc: Http404):
        """get_object_or_404 raises Http404; answer it in the same Problem+JSON format as every other error."""
        return self.handle_api_errors(request, NotFoundError(detail=str(exc) or None))

    def handle_missing_credentials(self, request, exc: AuthenticationError):
        error = NotAuthenticatedError(detail='Send an access token in the header: Authorization: Bearer <token>')
        return self.handle_api_errors(request, error)

    def handle_integrity_errors(self, request, exc: IntegrityError):
        """
        Database constraints are the final guard, so two simultaneous requests can't both succeed:
        - a constraint in CONSTRAINT_ERRORS becomes its error (e.g. 409 SEASON_OVERLAP, 409 HOLD_EXISTS);
        - any other unique constraint becomes 409 DUPLICATE, naming the fields (services need no duplicate checks of
          their own);
        - a check constraint becomes 422 VALIDATION_FAILED, naming its fields;
        - a NOT NULL column becomes 422 VALIDATION_FAILED, naming it (PatchDict lets clients send `null`).
        Any other integrity error (such as a foreign key to a missing row) is a bug, so it is raised as a 500.
        """
        cause = exc.__cause__
        name = getattr(getattr(cause, 'diag', None), 'constraint_name', None)
        if isinstance(cause, psycopg.errors.NotNullViolation):  # e.g. `null` sent in a partial update
            column = cause.diag.column_name
            error = ValidationFailedError(detail=f'{column} may not be null.',
                                          errors=[{'field': column, 'message': 'May not be null'}])
            return self.handle_api_errors(request, error)
        if name in CONSTRAINT_ERRORS:
            return self.handle_api_errors(request, CONSTRAINT_ERRORS[name]())
        if isinstance(cause, psycopg.errors.CheckViolation):
            fields = _check_constraint_fields(name) or ['']
            error = ValidationFailedError(detail=f'The values break the rule {name}.',
                                          errors=[{'field': field, 'message': f'Breaks {name}'} for field in fields])
            return self.handle_api_errors(request, error)

        violated = _violated_unique_constraint(exc)
        if violated is None:
            raise exc
        model, constraint = violated
        # Leave out the parent the record belongs to: a cabin number is unique "on this ship".
        fields = [name for name in constraint.fields if not model._meta.get_field(name).is_relation]
        fields = fields or list(constraint.fields)
        error = DuplicateError(
            detail=f"A {model._meta.verbose_name} with this {' and '.join(fields)} already exists.",
            errors=[{'field': name, 'message': 'Already in use'} for name in fields],
        )
        return self.handle_api_errors(request, error)


def _check_constraint_fields(name):
    """The fields a model CheckConstraint named `name` tests, e.g. ['min_days', 'max_days'] for ck_days_order."""
    def fields_in(node):
        if isinstance(node, Q):
            for child in node.children:
                yield from fields_in(child)
        elif isinstance(node, tuple):
            lookup, value = node
            yield lookup.split('__')[0]
            yield from fields_in(value)
        elif isinstance(node, F):
            yield node.name

    for model in apps.get_models():
        for constraint in model._meta.constraints:
            if isinstance(constraint, CheckConstraint) and constraint.name == name:
                return list(dict.fromkeys(fields_in(constraint.condition)))
    return []


def _violated_unique_constraint(exc: IntegrityError):
    """The (model, UniqueConstraint) that `exc` broke, or None if it isn't a unique violation of a known constraint."""
    if not isinstance(exc.__cause__, psycopg.errors.UniqueViolation):
        return None
    name = exc.__cause__.diag.constraint_name
    for model in apps.get_models():
        for constraint in model._meta.constraints:
            if isinstance(constraint, UniqueConstraint) and constraint.name == name:
                return model, constraint
    return None

