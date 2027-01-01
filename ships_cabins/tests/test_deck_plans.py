"""
Tests for reading deck plans (spec D2) on their own: checking and cleaning uploads, and finding the cabin-sized shapes
in an SVG. No database is used.
"""
import io

import pytest
from PIL import Image

from common.exceptions import ValidationFailedError
from ships_cabins.services.deck_plans import RASTER, SVG, find_regions, read_plan


def svg(body, view_box='0 0 400 200'):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="{view_box}">{body}</svg>').encode()


def image(format, size=(800, 600)):
    content = io.BytesIO()
    Image.new('RGB', size).save(content, format=format)
    return content.getvalue()


def refusal(content):
    with pytest.raises(ValidationFailedError) as refused:
        read_plan(content)
    return refused.value.errors[0]['message']


# -- Checking uploads

def test_an_svg_is_measured_by_its_view_box():
    plan = read_plan(svg('<rect x="0" y="0" width="10" height="10"/>'))

    assert (plan.kind, plan.extension, plan.content_type, plan.width, plan.height) == (
        SVG, 'svg', 'image/svg+xml', 400, 200)


@pytest.mark.parametrize('format, extension', [('PNG', 'png'), ('JPEG', 'jpg')])
def test_an_image_is_measured_in_pixels(format, extension):
    plan = read_plan(image(format))

    assert (plan.kind, plan.extension, plan.width, plan.height) == (RASTER, extension, 800, 600)


def test_whatever_could_run_in_a_browser_is_removed_from_an_svg():
    plan = read_plan(svg('<script>alert(1)</script>'
                         '<rect id="cabin-401" onclick="alert(2)" x="0" y="0" width="10" height="10"/>'
                         '<a href="https://example.com"><text>Link</text></a>'
                         '<use xlink:href="#cabin-401"/>'
                         '<foreignObject><div>html</div></foreignObject>'))

    stored = plan.content.decode()
    assert 'script' not in stored and 'alert' not in stored and 'foreignObject' not in stored
    assert 'example.com' not in stored
    assert 'href="#cabin-401"' in stored  # a link within the plan is kept
    assert '<svg xmlns="http://www.w3.org/2000/svg"' in stored  # written back without ns0: prefixes


@pytest.mark.parametrize('content, message', [
    (b'Just some text, named plan.svg', 'Upload an SVG, JPG or PNG'),
    (image('GIF'), 'Upload an SVG, JPG or PNG'),
    (b'<html><body></body></html>', 'Upload an SVG, JPG or PNG'),
    (svg('', view_box='10 10 400 200'), 'The SVG\'s viewBox must start at 0 0, the corner zone points are measured '
                                        'from'),
])
def test_other_files_are_refused(content, message):
    assert refusal(content) == message


def test_an_svg_with_entities_is_refused():
    """defusedxml refuses entity definitions, which can be used to exhaust memory ("billion laughs")."""
    content = b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]><svg xmlns="http://www.w3.org/2000/svg">&a;</svg>'

    assert refusal(content) == 'Upload an SVG, JPG or PNG'


# -- Finding shapes

def test_rectangles_polygons_and_straight_paths_are_found():
    regions, skipped = find_regions(svg(
        '<rect id="cabin-401" x="10" y="20" width="30" height="40"/>'
        '<polygon data-cabin="402" points="100,0 150,0 150,50 100,50"/>'
        '<path id="403" d="M 200 0 H 250 V 50 h -50 Z"/>'
        '<path id="curved" d="M 300 0 C 320 0 340 20 340 40 Z"/>'
        '<circle cx="5" cy="5" r="2"/>'))  # not a cabin shape, so neither found nor counted

    assert [(region.labels[0], region.points) for region in regions] == [
        ('cabin-401', [(10, 20), (40, 20), (40, 60), (10, 60)]),
        ('402', [(100, 0), (150, 0), (150, 50), (100, 50)]),
        ('403', [(200, 0), (250, 0), (250, 50), (200, 50)]),
    ]
    assert skipped == 1  # the curved path


def test_translate_and_scale_are_applied_and_rotations_skipped():
    regions, skipped = find_regions(svg(
        '<g transform="translate(100, 50)"><rect id="a" transform="scale(2)" x="0" y="0" width="10" height="5"/></g>'
        '<g transform="rotate(45)"><rect id="b" x="0" y="0" width="10" height="10"/></g>'))

    assert [region.points for region in regions] == [[(100, 50), (120, 50), (120, 60), (100, 60)]]
    assert skipped == 1


def test_a_shape_is_labelled_by_its_group_and_the_text_inside_it():
    regions, _ = find_regions(svg(
        '<g id="cabin-405"><rect id="rect7" x="0" y="0" width="50" height="50"/></g>'
        '<rect x="100" y="0" width="50" height="50"/><text x="110" y="30">406</text>'))

    assert [region.labels for region in regions] == [['rect7', 'cabin-405'], ['406']]
