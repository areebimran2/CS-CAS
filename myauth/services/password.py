from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from common.exceptions import ValidationFailedError
from myauth.models import User

RESET_TOKEN_CACHE_KEY = 'reset-token:{id}'
RESET_TOKEN_WINDOW = 900  # 15 minutes


def validate_user_password(password: str, user: User = None) -> None:
    """Checks `password` against the password policy (and, given a user, against their details). Raises 422."""
    try:
        validate_password(password, user=user)
    except ValidationError as exc:
        raise ValidationFailedError(
            detail='The password does not meet the password policy',
            errors=[{'field': 'password', 'message': message} for message in exc.messages],
        )
