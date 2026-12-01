from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.contrib.postgres.functions import RandomUUID
from django.db import models, transaction
from django.utils.translation import gettext_lazy as _
from phonenumber_field.modelfields import PhoneNumberField

from common.enums import FXMode, TFAMethod, UserStatus
from common.fields import PostgresEnumField
from common.functions import TxNow
from common.triggers import set_updated_at_trg


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        """
        Create and save a User with the given email and password.
        """
        if not email:
            raise ValueError("The given email must be set")
        email = self.normalize_email(email)
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)

        with transaction.atomic(using=self._db):
            user = self.model(email=email, **extra_fields)
            user.set_password(password)
            user.save(using=self._db)
            UserPreference.objects.create(user=user)
        return user

    create_user.alters_data = True

    def create_superuser(self, email, password=None, **extra_fields):
        """
        Create and save a SuperUser with the given email and password.
        """
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self.create_user(email, password, **extra_fields)

    create_superuser.alters_data = True


class User(AbstractBaseUser, PermissionsMixin):
    # AbstractBaseUser fields that are not used
    last_login = None

    id = models.UUIDField(primary_key=True, db_default=RandomUUID())

    # Note that CIEmailField uses citext type which is no longer maintained in favor of case-insensitive collation
    email = models.EmailField(db_collation='case_insensitive', null=False)

    # E.164. NOT NULL, unlike db.html: fields.html A2 and B1 make the phone required, and SMS sign-in needs it.
    phone = PhoneNumberField(null=False)

    # Keep password as a VARCHAR(128) as hashed passwords are typically fall under such length
    password = models.CharField(max_length=128, null=False, db_column='password_hash')

    twofa_enabled = models.BooleanField(db_default=True, null=False)
    twofa_method = models.TextField(db_default=TFAMethod.SMS, choices=TFAMethod.choices, null=True)
    status = PostgresEnumField('user_status', db_default=UserStatus.ACTIVE, choices=UserStatus.choices, null=False)
    designation = models.TextField(null=True)
    first_name = models.TextField(null=False)
    middle_name = models.TextField(null=True)
    last_name = models.TextField(null=False)
    created_at = models.DateTimeField(db_default=TxNow(), null=False)
    updated_at = models.DateTimeField(db_default=TxNow(), null=False)

    # Django specific fields for Django admin control
    is_superuser = models.BooleanField(
        _("superuser status"),
        default=False,
        db_default=False,
        help_text=_(
            "Designates that this user has all permissions without "
            "explicitly assigning them."
        ),
    )
    is_staff = models.BooleanField(
        _("staff status"),
        default=False,
        db_default=False,
        help_text=_("Designates whether the user can log into this admin site."),
    )

    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['first_name', 'last_name', 'phone']  # what createsuperuser asks for, besides email

    class Meta:
        db_table = 'users'
        constraints = [
            models.UniqueConstraint(
                fields=['phone'],
                name='users_phone_key',
            ),
            models.UniqueConstraint(
                fields=['email'],
                name='users_email_key',
            ),
            models.CheckConstraint(
                condition=models.Q(twofa_method__in=TFAMethod.values),
                name='users_twofa_method_check',
            )
        ]
        triggers = [
            set_updated_at_trg('trg_users_updated'),
        ]

    @property
    def is_active(self):
        return self.status == UserStatus.ACTIVE

    @is_active.setter
    def is_active(self, value):
        if value:
            self.status = UserStatus.ACTIVE
        else:
            self.status = UserStatus.SUSPENDED


class UserPreference(models.Model):
    user = models.OneToOneField(User, primary_key=True, on_delete=models.CASCADE, related_name='preferences')
    fx_mode = models.TextField(db_default=FXMode.MANUAL, choices=FXMode.choices, null=False)
    opt_in_enabled = models.BooleanField(db_default=False, null=False)  # not in db.html; fields.html N
    notify_cabin_avail = models.BooleanField(db_default=True, null=False)
    notify_flash_sale = models.BooleanField(db_default=True, null=False)
    notify_release_request = models.BooleanField(db_default=True, null=False)  # not in db.html; fields.html N

    class Meta:
        db_table = 'user_prefs'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(fx_mode__in=FXMode.values),
                name='user_prefs_fx_mode_check',
            )
        ]


# -- M2. Dashboard layout and N. browser push (not in db.html; stored per user)

class UserDashboard(models.Model):
    """Which widgets the user's dashboard shows and where. The FX mode preference is in UserPreference."""
    user = models.OneToOneField(User, primary_key=True, on_delete=models.CASCADE, related_name='dashboard')
    widgets = models.JSONField(null=False)  # [{widget, x, y, width, height}], see myauth/schemas/dashboard.py
    default_date_range_days = models.IntegerField(null=True)
    updated_at = models.DateTimeField(db_default=TxNow(), null=False)

    class Meta:
        db_table = 'user_dashboards'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(default_date_range_days__gte=1),
                name='user_dashboards_default_date_range_days_check',
            ),
        ]
        triggers = [
            set_updated_at_trg('trg_user_dashboards_updated'),
        ]


class PushSubscription(models.Model):
    """A browser's Web Push (VAPID) subscription, one per browser the user opted in on."""
    id = models.UUIDField(primary_key=True, db_default=RandomUUID())
    endpoint = models.TextField(null=False)
    p256dh = models.TextField(null=False)
    auth = models.TextField(null=False)
    created_at = models.DateTimeField(db_default=TxNow(), null=False)

    user = models.ForeignKey(User, on_delete=models.CASCADE, null=False, db_index=False)

    class Meta:
        db_table = 'push_subscriptions'
        constraints = [
            models.UniqueConstraint(
                fields=['endpoint'],
                name='push_subscriptions_endpoint_key',
            ),
        ]
        indexes = [
            models.Index(fields=['user'], name='idx_push_subscriptions_user'),
        ]
