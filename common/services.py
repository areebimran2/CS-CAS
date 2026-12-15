"""Helpers shared by the services in every app."""
from django.db import router
from django.db.models.deletion import Collector, ProtectedError, RestrictedError

from common.exceptions import InUseError


def update_instance(instance, changes: dict):
    """Set each field in `changes` on a model instance, save it, and return it. Used by update services."""
    for field, value in changes.items():
        setattr(instance, field, value)
    instance.save()
    return instance


def referring_models(instance, *, owned=()) -> set:
    """
    The models whose rows refer to `instance`, whatever their on_delete, leaving out `owned` ones: models whose rows
    belong to the instance and would go with it, such as a ship's currencies. Django's deletion collector finds the
    references, so ones added by later modules are covered without changing this code.
    """
    collector = Collector(using=router.db_for_write(type(instance)))
    try:
        collector.collect([instance])
    except ProtectedError as exc:
        referring = {type(obj) for obj in exc.protected_objects}
    except RestrictedError as exc:
        referring = {type(obj) for obj in exc.restricted_objects}
    else:
        referring = {model for model, rows in collector.data.items() if rows}
        referring |= {queryset.model for queryset in collector.fast_deletes if queryset.exists()}
        # SET_NULL and SET_DEFAULT references (e.g. a sailing's route) would be changed rather than deleted; they
        # still mean the record is in use.
        referring |= {field.model for (field, _), batches in collector.field_updates.items()
                      if any(batch.exists() if hasattr(batch, 'exists') else len(batch) for batch in batches)}
    return referring - {type(instance), *owned}


def model_names(models) -> str:
    """The models' plural names for messages, e.g. "bookings, holds"."""
    return ', '.join(sorted(str(model._meta.verbose_name_plural) for model in models))


def delete_if_unused(instance, *, owned=()) -> None:
    """
    Delete `instance` and the rows it owns (see referring_models), unless any other record refers to it (spec: "used
    records are archived, not deleted"). Otherwise 409 IN_USE.
    """
    if referring := referring_models(instance, owned=owned):
        raise InUseError(detail=f'This {instance._meta.verbose_name} is still referred to by: '
                                f'{model_names(referring)}. Archive it instead.')
    instance.delete()
