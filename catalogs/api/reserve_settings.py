from ninja import PatchDict, Router

from catalogs.schemas import ReserveSettingsIn, ReserveSettingsOut
from catalogs.services import reserve_settings as service
from common.access import requires

router = Router(tags=['C5. Reserve Settings'])


@router.get('', response=ReserveSettingsOut)
@requires('policies.view')
def get_reserve_settings(request):
    """
    Returns the reserve settings: how long holds last, when reminders are sent, and whether holds can be extended.
    """
    return service.get_reserve_settings()


@router.put('', response=ReserveSettingsOut)
@requires('policies.edit')
def update_reserve_settings(request, payload: PatchDict[ReserveSettingsIn]):
    """
    Updates the reserve settings. Only the fields sent are changed. Existing holds keep their expiry.
    """
    return service.update_reserve_settings(payload)
