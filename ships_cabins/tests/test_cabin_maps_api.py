"""
Tests for cabin maps (spec D2): a ship's deck plan versions, their uploaded plans, and the zones that link the plan to
cabins. Ship A has cabins 401, 402 (Premium) and 501 (Suite). Storage is replaced by an in-memory one.
"""
import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test.client import MULTIPART_CONTENT
from PIL import Image

from catalogs.models import CabinCategory
from common.enums import MapStatus
from ships_cabins.models import Cabin, CabinMap, CabinMapZone, Ship
from ships_cabins.services import cabin_maps as service

PLAN = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">'
        '<rect id="cabin-401" x="10" y="10" width="50" height="50"/>'
        '<rect x="100" y="10" width="50" height="50"/><text x="110" y="40">402</text>'
        '<rect id="999" x="200" y="10" width="50" height="50"/>'
        '<path d="M 300 10 Q 320 0 340 10 Z"/>'
        '<script>alert(1)</script></svg>').encode()


@pytest.fixture
def storage(monkeypatch):
    """Stored files, by URL, instead of the bucket."""
    files = {}

    def store(content, *, folder, extension, content_type):
        url = f'https://storage.test/{folder}/{len(files) + 1}.{extension}'
        files[url] = content
        return url

    monkeypatch.setattr(service, 'store', store)
    monkeypatch.setattr(service, 'read_file', files.__getitem__)
    monkeypatch.setattr(service, 'delete_file', files.pop)
    return files


@pytest.fixture
def ship(db):
    ship = Ship.objects.create(name='Ship A')
    premium, suite = CabinCategory.objects.get(name='Premium'), CabinCategory.objects.get(name='Suite')
    for number, category in [('401', premium), ('402', premium), ('501', suite)]:
        Cabin.objects.create(ship=ship, number=number, name=f'Cabin {number}', category=category)
    return ship


def cabin(ship, number):
    return Cabin.objects.get(ship=ship, number=number)


def maps_url(ship, *path):
    return '/'.join([f'/api/ships/{ship.id}/cabin-maps', *map(str, path)])


def upload(client, ship, cabin_map, content, name='plan.svg', content_type='image/svg+xml'):
    file = SimpleUploadedFile(name, content, content_type=content_type)
    return client.post(maps_url(ship, cabin_map['id'], 'file'), {'file': file}, content_type=MULTIPART_CONTENT)


def box(x, y, size=50):
    return {'points': [[x, y], [x + size, y], [x + size, y + size], [x, y + size]]}


@pytest.fixture
def draft(superuser_client, storage, ship):
    """A draft with the SVG plan uploaded."""
    cabin_map = superuser_client.post(maps_url(ship), {'notes': 'Deck 4'}).json()
    return upload(superuser_client, ship, cabin_map, PLAN).json()


# -- Versions

def test_versions_are_numbered_per_ship_and_never_reused(superuser_client, ship):
    first = superuser_client.post(maps_url(ship), {}).json()
    superuser_client.post(maps_url(ship, first['id'], 'archive'))
    second = superuser_client.post(maps_url(ship), {}).json()

    assert (first['version'], first['status'], second['version']) == (1, 'draft', 2)


def test_activating_a_draft_archives_the_active_map(superuser_client, storage, ship, draft):
    superuser_client.post(maps_url(ship, draft['id'], 'activate'))
    newer = superuser_client.post(maps_url(ship, draft['id'], 'copy')).json()

    response = superuser_client.post(maps_url(ship, newer['id'], 'activate'))

    assert response.json()['status'] == 'active'
    assert CabinMap.objects.get(id=draft['id']).status == MapStatus.ARCHIVED
    assert superuser_client.get(maps_url(ship, 'active')).json()['id'] == newer['id']


def test_a_draft_needs_a_plan_to_be_activated(superuser_client, ship):
    cabin_map = superuser_client.post(maps_url(ship), {}).json()

    response = superuser_client.post(maps_url(ship, cabin_map['id'], 'activate'))

    assert response.json()['errors'] == [{'field': 'file', 'message': 'Upload the deck plan first'}]


def test_only_drafts_can_change(superuser_client, storage, ship, draft):
    superuser_client.post(maps_url(ship, draft['id'], 'activate'))

    for response in [superuser_client.put(maps_url(ship, draft['id']), {'notes': 'Changed'}),
                     upload(superuser_client, ship, draft, PLAN),
                     superuser_client.put(maps_url(ship, draft['id'], 'zones'), {'zones': []}),
                     superuser_client.delete(maps_url(ship, draft['id']))]:
        assert response.status_code == 409
        assert response.json()['type'] == 'MAP_NOT_DRAFT'


def test_no_active_map_and_maps_of_other_ships_are_not_found(superuser_client, ship, draft):
    other_ship = Ship.objects.create(name='Ship B')

    assert superuser_client.get(maps_url(ship, 'active')).status_code == 404
    assert superuser_client.get(maps_url(other_ship, draft['id'])).status_code == 404


# -- The plan

def test_an_svg_plan_is_stored_cleaned_with_its_size(storage, draft):
    assert (draft['file_type'], draft['width'], draft['height'], draft['raster_url']) == ('svg', 400, 200, None)
    assert b'script' not in storage[draft['svg_url']]


def test_an_image_plan_is_stored_by_its_content(django_capture_on_commit_callbacks, superuser_client, storage, ship,
                                                draft):
    content = io.BytesIO()
    Image.new('RGB', (1200, 600)).save(content, format='PNG')

    with django_capture_on_commit_callbacks(execute=True):
        body = upload(superuser_client, ship, draft, content.getvalue(), name='deck.jpg',
                      content_type='image/jpeg').json()

    assert (body['file_type'], body['svg_url'], body['width']) == ('raster', None, 1200)
    assert body['raster_url'].endswith('.png')  # judged by its content, not its name
    assert draft['svg_url'] not in storage  # the old plan is deleted


def test_other_files_and_large_files_are_refused(settings, superuser_client, ship, draft):
    renamed = upload(superuser_client, ship, draft, b'not a plan', name='plan.png', content_type='image/png')
    settings.CABIN_MAP_MAX_BYTES = 100
    too_large = upload(superuser_client, ship, draft, PLAN)

    assert renamed.json()['errors'] == [{'field': 'file', 'message': 'Upload an SVG, JPG or PNG'}]
    assert too_large.status_code == 422


def test_a_new_plan_clears_the_zones(superuser_client, ship, draft):
    superuser_client.put(maps_url(ship, draft['id'], 'zones'),
                         {'zones': [{'cabin_id': str(cabin(ship, '401').id), 'polygon': box(10, 10)}]})

    body = upload(superuser_client, ship, draft, PLAN).json()

    assert body['zones'] == []


# -- Detecting zones

def test_detection_suggests_a_cabin_for_each_labelled_shape(superuser_client, ship, draft):
    body = superuser_client.get(maps_url(ship, draft['id'], 'detected-zones')).json()

    assert [(zone['label'], zone['suggested_cabin_id']) for zone in body['zones']] == [
        ('cabin-401', str(cabin(ship, '401').id)), ('402', str(cabin(ship, '402').id)), ('999', None)]
    assert body['zones'][0]['polygon'] == box(10, 10)
    assert [item['number'] for item in body['unmatched_cabins']] == ['501']
    assert body['skipped'] == 1  # the curved path
    assert not CabinMapZone.objects.exists()  # nothing is saved


# -- Zones

def test_zones_link_the_plan_to_cabins(superuser_client, ship, draft):
    zones = [{'cabin_id': str(cabin(ship, number).id), 'polygon': box(x, 10)} for number, x in [('401', 10),
                                                                                              ('402', 100)]]

    response = superuser_client.put(maps_url(ship, draft['id'], 'zones'), {'zones': zones})

    assert [(zone['cabin_number'], zone['cabin_is_archived']) for zone in response.json()] == [
        ('401', False), ('402', False)]
    stored = superuser_client.get(maps_url(ship, draft['id'])).json()
    assert [item['number'] for item in stored['unmapped_cabins']] == ['501']


def test_invalid_zones_are_refused_by_position(superuser_client, ship, draft):
    archived = cabin(ship, '501')
    Cabin.objects.filter(id=archived.id).update(is_archived=True)
    other_ship_cabin = Cabin.objects.create(ship=Ship.objects.create(name='Ship B'), number='1', name='Cabin 1',
                                            category=archived.category)
    zones = [
        {'cabin_id': str(cabin(ship, '401').id), 'polygon': box(10, 10)},
        {'cabin_id': str(cabin(ship, '401').id), 'polygon': box(100, 10)},  # repeated
        {'cabin_id': str(archived.id), 'polygon': box(200, 10)},
        {'cabin_id': str(other_ship_cabin.id), 'polygon': box(300, 10)},
        {'cabin_id': str(cabin(ship, '402').id), 'polygon': box(380, 10)},  # past the plan's 400 width
    ]

    response = superuser_client.put(maps_url(ship, draft['id'], 'zones'), {'zones': zones})

    assert [error['field'] for error in response.json()['errors']] == [
        'zones[1].cabin_id', 'zones[2].cabin_id', 'zones[3].cabin_id', 'zones[4].polygon']
    assert not CabinMapZone.objects.exists()


def test_one_zone_can_change_but_not_to_a_cabin_already_mapped(superuser_client, ship, draft):
    zones = [{'cabin_id': str(cabin(ship, number).id), 'polygon': box(x, 10)} for number, x in [('401', 10),
                                                                                              ('402', 100)]]
    first = superuser_client.put(maps_url(ship, draft['id'], 'zones'), {'zones': zones}).json()[0]

    moved = superuser_client.put(maps_url(ship, draft['id'], 'zones', first['id']), {'polygon': box(20, 20)})
    clash = superuser_client.put(maps_url(ship, draft['id'], 'zones', first['id']),
                                 {'cabin_id': str(cabin(ship, '402').id)})

    assert moved.json()['polygon'] == box(20, 20)
    assert clash.json()['errors'] == [{'field': 'cabin_id', 'message': 'The cabin already has a zone on this map'}]


# -- Copying and deleting

def test_a_copy_keeps_the_zones_and_shares_the_plan(superuser_client, storage, ship, draft):
    superuser_client.put(maps_url(ship, draft['id'], 'zones'),
                         {'zones': [{'cabin_id': str(cabin(ship, '401').id), 'polygon': box(10, 10)}]})
    superuser_client.post(maps_url(ship, draft['id'], 'activate'))

    copy = superuser_client.post(maps_url(ship, draft['id'], 'copy')).json()
    superuser_client.delete(maps_url(ship, copy['id']))

    assert (copy['version'], copy['status'], copy['svg_url']) == (2, 'draft', draft['svg_url'])
    assert [zone['cabin_number'] for zone in copy['zones']] == ['401']
    assert draft['svg_url'] in storage  # still the active map's plan


def test_deleting_a_draft_deletes_its_plan(django_capture_on_commit_callbacks, superuser_client, storage, ship,
                                          draft):
    with django_capture_on_commit_callbacks(execute=True):
        response = superuser_client.delete(maps_url(ship, draft['id']))

    assert response.status_code == 204
    assert storage == {}
