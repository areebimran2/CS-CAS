"""
Reading uploaded deck plans (spec D2): checking that a file really is an SVG, a JPG or a PNG, making an SVG safe to
show in staff's browsers, and finding the cabin-sized shapes in an SVG (spec.html C: "SVG auto-detect paths").

It only works with the bytes it is given: no database and no storage, so it can be tested with small files.
"""
import io
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple
from xml.etree import ElementTree

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring
from PIL import Image, UnidentifiedImageError

from common.exceptions import ValidationFailedError

SVG, RASTER = 'svg', 'raster'
SVG_NS, XLINK_NS = 'http://www.w3.org/2000/svg', 'http://www.w3.org/1999/xlink'
IMAGE_TYPES = {'JPEG': ('jpg', 'image/jpeg'), 'PNG': ('png', 'image/png')}  # Pillow's name -> extension, type
MAX_PIXELS = 50_000_000
UNSAFE_ELEMENTS = {'script', 'foreignObject'}  # what could run code, or show a page, inside the plan

NUMBER = re.compile(r'-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')
PATH_TOKEN = re.compile(rf'{NUMBER.pattern}|[A-Za-z]')
TRANSFORM = re.compile(r'(\w+)\s*\(([^)]*)\)')
STRAIGHT_LINES = set('MmLlHhVvZz')  # path commands with no curves or arcs
IDENTITY = (1.0, 1.0, 0.0, 0.0)  # a transform as (scale x, scale y, move x, move y)

# Written back without "ns0:" prefixes when a cleaned SVG is stored.
ElementTree.register_namespace('', SVG_NS)
ElementTree.register_namespace('xlink', XLINK_NS)

Point = Tuple[float, float]


@dataclass(frozen=True)
class Plan:
    """A checked deck plan, ready to store: its kind, the bytes to store, and its size (zone points are within it)."""
    kind: str
    content: bytes
    extension: str
    content_type: str
    width: float
    height: float


@dataclass(frozen=True)
class Region:
    """A shape found in an SVG, with the names it could be labelled by: its own, its groups', then text inside it."""
    points: List[Point]
    labels: List[str]


def read_plan(content: bytes) -> Plan:
    """The deck plan in an uploaded file, judged by its content, not its name. Anything else is refused (422)."""
    try:
        return _read_image(content)
    except UnidentifiedImageError:
        return _read_svg(content)


def find_regions(content: bytes) -> Tuple[List[Region], int]:
    """
    The shapes in a stored SVG that could be cabins, and how many were skipped because they have curves or are rotated
    or skewed. Rectangles, polygons and paths of straight lines are read; `translate` and `scale` transforms are
    applied.
    """
    shapes, texts, skipped = [], [], 0
    for element, transform, groups in _walk(fromstring(content)):
        tag = _local(element.tag)
        if tag == 'text':
            position = _text_position(element)
            if transform and position:
                texts.append((_apply(transform, position), ''.join(element.itertext()).strip()))
        elif tag in SHAPES:
            points = SHAPES[tag](element)
            if transform is None or not points or len(points) < 3:
                skipped += 1
            else:
                own = [element.get('data-cabin'), element.get('id')]
                shapes.append(([_apply(transform, point) for point in points], [*own, *reversed(groups)]))

    regions = []
    for points, names in shapes:
        inside = [text for position, text in texts if _inside(position, points)]
        regions.append(Region(points, [name for name in [*names, *inside] if name]))
    return regions, skipped


# -- Checking an upload

def _read_image(content) -> Plan:
    try:
        image = Image.open(io.BytesIO(content))
    except Image.DecompressionBombError:
        raise _invalid(f'The image is larger than {MAX_PIXELS:,} pixels')
    if image.format not in IMAGE_TYPES:
        raise _invalid('Upload an SVG, JPG or PNG')
    width, height = image.size
    if width * height > MAX_PIXELS:
        raise _invalid(f'The image is larger than {MAX_PIXELS:,} pixels')
    try:
        image.verify()
    except (OSError, SyntaxError, ValueError):
        raise _invalid('The image is damaged')
    extension, content_type = IMAGE_TYPES[image.format]
    return Plan(RASTER, content, extension, content_type, float(width), float(height))


def _read_svg(content) -> Plan:
    try:
        root = fromstring(content)
    except (ParseError, DefusedXmlException):
        raise _invalid('Upload an SVG, JPG or PNG')
    if _local(root.tag) != 'svg':
        raise _invalid('Upload an SVG, JPG or PNG')
    width, height = _svg_size(root)
    _make_safe(root)
    return Plan(SVG, ElementTree.tostring(root, encoding='utf-8', xml_declaration=True), 'svg', 'image/svg+xml',
                width, height)


def _svg_size(root) -> Tuple[float, float]:
    """The size zone points are measured in: the viewBox, or else the width and height."""
    view_box = _numbers(root.get('viewBox', ''))
    if len(view_box) == 4:
        min_x, min_y, width, height = view_box
        if (min_x, min_y) != (0, 0):
            raise _invalid('The SVG\'s viewBox must start at 0 0, the corner zone points are measured from')
    else:
        width, height = _length(root.get('width')), _length(root.get('height'))
    if not (width and height and width > 0 and height > 0):
        raise _invalid('The SVG needs a viewBox, or a width and height in pixels')
    return width, height


def _make_safe(root) -> None:
    """Remove what could run in a browser: scripts, embedded pages, `on...` event handlers, and links elsewhere."""
    for parent in list(root.iter()):
        for child in list(parent):
            if _local(child.tag) in UNSAFE_ELEMENTS:
                parent.remove(child)
    for element in root.iter():
        for name in list(element.attrib):
            attribute, value = _local(name), element.attrib[name].strip().lower()
            if attribute.startswith('on') or (attribute == 'href' and not value.startswith(('#', 'data:image/'))):
                del element.attrib[name]


def _invalid(message):
    return ValidationFailedError(errors=[{'field': 'file', 'message': message}])


# -- Shapes

def _rect(element) -> List[Point]:
    x, y = _length(element.get('x')) or 0.0, _length(element.get('y')) or 0.0
    width, height = _length(element.get('width')), _length(element.get('height'))
    if not (width and height):
        return []
    return [(x, y), (x + width, y), (x + width, y + height), (x, y + height)]


def _polygon(element) -> List[Point]:
    values = _numbers(element.get('points', ''))
    return _without_closing_point(list(zip(values[::2], values[1::2])))


def _path(element) -> List[Point]:
    """The corners of a path drawn with straight lines only (M, L, H, V, Z). Curves and arcs give no points."""
    tokens = iter(PATH_TOKEN.findall(element.get('d', '')))
    points, x, y, command = [], 0.0, 0.0, None
    try:
        for token in tokens:
            if token.isalpha():
                command = token
                if command not in STRAIGHT_LINES:
                    return []
                if command in 'Zz':
                    continue
                token = next(tokens)
            relative = command.islower()
            if command in 'Hh':
                x = float(token) + (x if relative else 0)
            elif command in 'Vv':
                y = float(token) + (y if relative else 0)
            else:  # a move or a line: an x and a y
                dx, dy = float(token), float(next(tokens))
                x, y = (x + dx, y + dy) if relative else (dx, dy)
            points.append((x, y))
    except (StopIteration, ValueError, TypeError, AttributeError):  # numbers missing, or a number with no command
        return []
    return _without_closing_point(points)


SHAPES = {'rect': _rect, 'polygon': _polygon, 'path': _path}


def _without_closing_point(points):
    return points[:-1] if len(points) > 1 and points[0] == points[-1] else points


def _inside(point, polygon) -> bool:
    """Whether a point is inside a polygon (counting the edges a ray to its right crosses)."""
    x, y = point
    inside = False
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _text_position(element) -> Optional[Point]:
    """Where a text starts: its own x and y, or its first tspan's."""
    for source in [element, *element]:
        x, y = _numbers(source.get('x', '')), _numbers(source.get('y', ''))
        if x and y:
            return x[0], y[0]
    return None


# -- Transforms

def _walk(element, transform=IDENTITY, groups=()):
    """
    Each element inside `element`, with the transform from its coordinates to the plan's (None when one of them
    rotates or skews) and the ids of the groups it's in.
    """
    for child in element:
        own = _transform(child.get('transform'))
        combined = _compose(transform, own) if transform and own else None
        yield child, combined, groups
        inner_groups = (*groups, child.get('id')) if _local(child.tag) == 'g' and child.get('id') else groups
        yield from _walk(child, combined, inner_groups)


def _transform(text):
    """A transform list of `translate` and `scale` steps as one (scale x, scale y, move x, move y), or None."""
    result = IDENTITY
    for name, arguments in TRANSFORM.findall(text or ''):
        values = _numbers(arguments)
        if name == 'translate' and 1 <= len(values) <= 2:
            step = (1.0, 1.0, values[0], values[1] if len(values) == 2 else 0.0)
        elif name == 'scale' and 1 <= len(values) <= 2:
            step = (values[0], values[-1], 0.0, 0.0)
        else:  # matrix, rotate, skewX, skewY
            return None
        result = _compose(result, step)
    return result


def _compose(outer, inner):
    """The transform that applies `inner`, then `outer`."""
    osx, osy, otx, oty = outer
    isx, isy, itx, ity = inner
    return osx * isx, osy * isy, osx * itx + otx, osy * ity + oty


def _apply(transform, point) -> Point:
    scale_x, scale_y, move_x, move_y = transform
    return round(scale_x * point[0] + move_x, 2), round(scale_y * point[1] + move_y, 2)


# -- Reading values

def _numbers(text) -> List[float]:
    return [float(number) for number in NUMBER.findall(text or '')]


def _length(text) -> Optional[float]:
    """A length such as "800" or "800px". Percentages and missing lengths give None."""
    if not text or text.strip().endswith('%'):
        return None
    numbers = _numbers(text)
    return numbers[0] if numbers else None


def _local(tag) -> str:
    """A tag or attribute name without its namespace: "{http://www.w3.org/2000/svg}rect" is "rect"."""
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''
