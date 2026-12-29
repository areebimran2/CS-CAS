"""The audit log (Plain_Spec Q): who changed what, with before and after. Services record their changes here."""
import json

from django.core.serializers.json import DjangoJSONEncoder

from reports.models import AuditLog


def record(*, actor, entity: str, entity_id, action: str, before=None, after=None) -> AuditLog:
    """Write one audit row. `before` and `after` may hold decimals, ids and moments; they are stored as JSON text."""
    return AuditLog.objects.create(actor=actor, entity=entity, entity_id=entity_id, action=action,
                                   before=_as_json(before), after=_as_json(after))


def _as_json(value):
    return None if value is None else json.loads(json.dumps(value, cls=DjangoJSONEncoder))
