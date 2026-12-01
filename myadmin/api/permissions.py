from typing import List

from ninja import Router

from common.access import requires
from myadmin.models import Permission
from myadmin.schemas import PermissionOut

router = Router(tags=['B3. Permissions'])


@router.get('', response=List[PermissionOut])
@requires('roles.view')
def list_permissions(request):
    """
    Returns every permission a role can grant, by key. Not paginated: the roles screen shows them all as a
    checklist.
    """
    return Permission.objects.order_by('key')
