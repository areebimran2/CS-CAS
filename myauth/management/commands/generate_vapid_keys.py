"""`manage.py generate_vapid_keys`: a new key pair for browser push, printed as the .env lines to add."""
import base64

from cryptography.hazmat.primitives import serialization
from django.core.management.base import BaseCommand
from py_vapid import Vapid


class Command(BaseCommand):
    help = 'Print a new VAPID key pair for browser push, as VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY lines for .env.'

    def handle(self, *args, **options):
        vapid = Vapid()
        vapid.generate_keys()
        private = vapid.private_key.private_numbers().private_value.to_bytes(32, 'big')
        public = vapid.public_key.public_bytes(serialization.Encoding.X962,
                                               serialization.PublicFormat.UncompressedPoint)
        self.stdout.write(f'VAPID_PUBLIC_KEY={_base64url(public)}')
        self.stdout.write(f'VAPID_PRIVATE_KEY={_base64url(private)}')


def _base64url(raw: bytes) -> str:
    """The unpadded base64url text browsers and pywebpush use for these keys."""
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()
