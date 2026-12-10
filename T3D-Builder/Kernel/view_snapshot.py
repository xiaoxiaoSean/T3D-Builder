"""Bounded, presentation-only software snapshots of ``presentation.display`` data.

Public API: render(scene, spec=None) returns a JSON-ready PNG image envelope.
scene = {"bodies": [{"id": str, "vertices": [[x,y,z], ...],
                     "triangles": [i,j,k, ...], "color": "#RRGGBB" | None}],
         "lines": [[[x,y,z], ...], ...]}
Vertices are already tessellated world-space display coordinates. Inputs are
never mutated. This module imports only the standard library and performs no
modeling, tessellation, file access, or worker registration.

spec supports resolution (integer square size or [width,height], default 512),
direction (target-to-camera vector, default [1,-1.35,1]), target (bounds center
by default), distance (positive world units, fitted by default), up (default
[0,0,1]), fov (horizontal degrees, default 48), near/far (positive camera-space
world distances), and background (#RRGGBB, default #11171F). A parallel up vector
uses the least-aligned world axis to define a deterministic camera roll.

Limits raise ValueError, including raster work exhaustion. No partial image is
returned. Images use perspective projection, double-sided flat-shaded triangles,
reciprocal-depth occlusion, and one-pixel depth-tested sketch polylines.

Integration: call render(presentation.display(built), spec) at a presentation
boundary. An explicit snapshot tool can forward mimeType/data as an inline image
content block and return the remaining metadata as structured data. Exact model
state must continue through its existing exact serialization path.
"""

import base64
import math
import struct
import zlib
from array import array
from collections.abc import Mapping


MAX_DIMENSION = 1024
MAX_PIXELS = 1024 * 1024
MAX_BODIES = 4096
MAX_VERTICES = 200000
MAX_TRIANGLES = 50000
MAX_LINE_POINTS = 50000
MAX_RASTER_WORK = 16000000
_PALETTE = ((239, 153, 95), (114, 179, 220), (139, 200, 163), (205, 163, 237))
_LINE_COLOR = bytes((109, 194, 241))


def _sequence(value, name):
    if not isinstance(value, (list, tuple)):
        raise ValueError(name + ' must be an array.')
    return value


def _number(value, name):
    if isinstance(value, bool):
        raise ValueError(name + ' must be a finite display number.')
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(name + ' must be a finite display number.') from None
    if not math.isfinite(result) or abs(result) > 1e100:
        raise ValueError(name + ' must be finite with magnitude at most 1e100.')
    return result


def _vector(value, name):
    values = _sequence(value, name)
    if len(values) != 3:
        raise ValueError(name + ' must have three components.')
    return tuple(_number(component, name) for component in values)


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2],
            a[0]*b[1] - a[1]*b[0])


def _unit(value, name):
    length = math.hypot(*value)
    if length == 0:
        raise ValueError(name + ' must be nonzero.')
    return tuple(component / length for component in value)


def _color(value, default):
    if value is None:
        return default
    if not isinstance(value, str) or len(value) != 7 or value[0] != '#':
        raise ValueError('Colors must use #RRGGBB.')
    if any(character not in '0123456789abcdefABCDEF' for character in value[1:]):
        raise ValueError('Colors must use #RRGGBB.')
    return tuple(int(value[index:index+2], 16) for index in (1, 3, 5))


def _scene(scene):
    if not isinstance(scene, Mapping):
        raise ValueError('scene must be an object from presentation.display.')
    bodies = _sequence(scene.get('bodies', []), 'bodies')
    lines = _sequence(scene.get('lines', []), 'lines')
    if len(bodies) > MAX_BODIES or len(lines) > MAX_LINE_POINTS:
        raise ValueError('Scene collection limit exceeded.')
    meshes, polylines = [], []
    low, high = [math.inf]*3, [-math.inf]*3
    vertex_count = triangle_count = line_point_count = 0

    def point(value):
        position = _vector(value, 'vertex')
        for axis in range(3):
            low[axis] = min(low[axis], position[axis])
            high[axis] = max(high[axis], position[axis])
        return position

    for index, body in enumerate(bodies):
        if not isinstance(body, Mapping):
            raise ValueError('Each body must be an object.')
        vertices = _sequence(body.get('vertices'), 'vertices')
        indices = _sequence(body.get('triangles'), 'triangles')
        vertex_count += len(vertices)
        triangle_count += len(indices)//3
        if vertex_count > MAX_VERTICES or triangle_count > MAX_TRIANGLES:
            raise ValueError('Scene vertex or triangle limit exceeded.')
        if len(indices) % 3:
            raise ValueError('triangles must contain flat index triples.')
        for entry in indices:
            if type(entry) is not int or not 0 <= entry < len(vertices):
                raise ValueError('Triangle index is outside its vertex array.')
        meshes.append(([point(vertex) for vertex in vertices], indices,
                       _color(body.get('color'), _PALETTE[index % len(_PALETTE)])))
    for line in lines:
        values = _sequence(line, 'polyline')
        line_point_count += len(values)
        if line_point_count > MAX_LINE_POINTS:
            raise ValueError('Scene line point limit exceeded.')
        polylines.append([point(vertex) for vertex in values])
    if low[0] == math.inf:
        center, radius = (0.0, 0.0, 0.0), 1.0
    else:
        center = tuple(a/2 + b/2 for a, b in zip(low, high))
        radius = math.hypot(*(b/2 - a/2 for a, b in zip(low, high))) or 1.0
    return meshes, polylines, center, radius, triangle_count


def _resolution(spec):
    resolution = spec.get('resolution', 512)
    if type(resolution) is int:
        width = height = resolution
    else:
        values = _sequence(resolution, 'resolution')
        if len(values) != 2:
            raise ValueError('resolution must be an integer or [width,height].')
        width, height = values
    if (type(width) is not int or type(height) is not int or
            not 1 <= width <= MAX_DIMENSION or not 1 <= height <= MAX_DIMENSION or
            width*height > MAX_PIXELS):
        raise ValueError('Resolution exceeds the dimension or pixel limit.')
    return width, height


def _camera(spec, center, radius):
    width, height = _resolution(spec)
    direction = _unit(_vector(spec.get('direction', (1, -1.35, 1)), 'direction'), 'direction')
    forward = tuple(-component for component in direction)
    up = _unit(_vector(spec.get('up', (0, 0, 1)), 'up'), 'up')
    right = _cross(forward, up)
    if math.hypot(*right) < 1e-8:
        axis = min(range(3), key=lambda index: abs(forward[index]))
        up = tuple(float(index == axis) for index in range(3))
        right = _cross(forward, up)
    right = _unit(right, 'camera right')
    up = _unit(_cross(right, forward), 'camera up')
    target = _vector(spec.get('target', center), 'target')
    fov = _number(spec.get('fov', 48), 'fov')
    if not 1 <= fov <= 170:
        raise ValueError('fov must be between 1 and 170 horizontal degrees.')
    tangent_x = math.tan(math.radians(fov)/2)
    tangent_y = tangent_x*height/width
    # A bounding sphere fits both image axes, with ten percent margin.
    fit_radius = radius + math.hypot(*_sub(center, target))
    fitted = fit_radius*1.1 / math.sin(math.atan(min(tangent_x, tangent_y)))
    distance = _number(spec.get('distance', fitted), 'distance')
    if distance <= 0:
        raise ValueError('distance must be positive.')
    near = _number(spec.get('near', distance*1e-5), 'near')
    far = _number(spec.get('far', max(distance + fit_radius*4, near*100)), 'far')
    if not 1e-100 <= near < far:
        raise ValueError('Require 1e-100 <= near < far.')
    return width, height, target, direction, distance, right, up, forward, tangent_x, tangent_y, near, far, fov


def _clip(polygon, planes):
    """Sutherland-Hodgman clipping in camera space before division by z."""
    for plane in planes:
        if not polygon:
            break
        output = []
        previous = polygon[-1]
        previous_distance = _dot(previous, plane[:3]) + plane[3]
        for current in polygon:
            current_distance = _dot(current, plane[:3]) + plane[3]
            if (previous_distance >= 0) != (current_distance >= 0):
                fraction = previous_distance / (previous_distance - current_distance)
                output.append(tuple(a + fraction*(b-a) for a, b in zip(previous, current)))
            if current_distance >= 0:
                output.append(current)
            previous, previous_distance = current, current_distance
        polygon = output
    return polygon


def _edge(a, b, x, y):
    return (b[0]-a[0])*(y-a[1]) - (b[1]-a[1])*(x-a[0])


def _triangle(points, color, pixels, depth, width, height, budget):
    a, b, c = points
    area = _edge(a, b, c[0], c[1])
    if area == 0:
        return
    if area < 0:
        b, c = c, b
        area = -area
    x0 = max(0, math.ceil(min(a[0], b[0], c[0]) - .5))
    x1 = min(width-1, math.floor(max(a[0], b[0], c[0]) - .5))
    y0 = max(0, math.ceil(min(a[1], b[1], c[1]) - .5))
    y1 = min(height-1, math.floor(max(a[1], b[1], c[1]) - .5))
    if x0 > x1 or y0 > y1:
        return
    budget((x1-x0+1)*(y1-y0+1))
    for y in range(y0, y1+1):
        for x in range(x0, x1+1):
            wa = _edge(b, c, x+.5, y+.5)
            wb = _edge(c, a, x+.5, y+.5)
            wc = _edge(a, b, x+.5, y+.5)
            if min(wa, wb, wc) < 0:
                continue
            inverse_depth = (wa/area)*a[2] + (wb/area)*b[2] + (wc/area)*c[2]
            index = y*width + x
            if inverse_depth > depth[index]:
                depth[index] = inverse_depth
                pixels[index*3:index*3+3] = color


def _line(a, b, planes, project, pixels, depth, width, height, budget):
    for plane in planes:
        da = _dot(a, plane[:3]) + plane[3]
        db = _dot(b, plane[:3]) + plane[3]
        if da < 0 and db < 0:
            return
        if (da >= 0) != (db >= 0):
            fraction = da/(da-db)
            crossing = tuple(x + fraction*(y-x) for x, y in zip(a, b))
            if da < 0:
                a = crossing
            else:
                b = crossing
    a, b = project(a), project(b)
    steps = max(1, math.ceil(max(abs(b[0]-a[0]), abs(b[1]-a[1]))))
    budget(steps+1)
    for step in range(steps+1):
        fraction = step/steps
        x = math.floor(a[0] + fraction*(b[0]-a[0]))
        y = math.floor(a[1] + fraction*(b[1]-a[1]))
        if not (0 <= x < width and 0 <= y < height):
            continue
        inverse_depth = a[2] + fraction*(b[2]-a[2])
        index = y*width+x
        # A small relative bias keeps coplanar sketch strokes visible.
        if inverse_depth*(1+1e-7) >= depth[index]:
            depth[index] = max(depth[index], inverse_depth)
            pixels[index*3:index*3+3] = _LINE_COLOR


def _png(pixels, width, height):
    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data +
                struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff))
    stride = width*3
    scanlines = bytearray()
    for row in range(height):
        scanlines.append(0)
        scanlines.extend(pixels[row*stride:(row+1)*stride])
    header = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) +
            chunk(b'IDAT', zlib.compress(scanlines, 6)) + chunk(b'IEND', b''))


def render(scene, spec=None):
    """Return an approximate inline PNG snapshot or raise ValueError.

    Metadata includes the effective camera, input triangle count, generated
    raster triangle count, and consumed raster work. All floating-point values
    are presentation data. Unknown spec fields are rejected to catch typos.
    """
    if spec is None:
        spec = {}
    if not isinstance(spec, Mapping):
        raise ValueError('spec must be an object.')
    allowed = {'resolution', 'direction', 'target', 'distance', 'up', 'fov', 'near', 'far', 'background'}
    if any(key not in allowed for key in spec):
        raise ValueError('Unknown snapshot spec field.')
    # Validate the resolution before processing potentially large scene arrays.
    _resolution(spec)
    meshes, lines, center, radius, triangle_count = _scene(scene)
    (width, height, target, direction, distance, right, up, forward,
     tangent_x, tangent_y, near, far, fov) = _camera(spec, center, radius)
    background = _color(spec.get('background'), (17, 23, 31))
    pixels = bytearray(bytes(background)*(width*height))
    depth = array('d', [0.0])*(width*height)
    planes = ((0, 0, 1, -near), (0, 0, -1, far),
              (1, 0, tangent_x, 0), (-1, 0, tangent_x, 0),
              (0, 1, tangent_y, 0), (0, -1, tangent_y, 0))
    work = 0
    raster_triangles = 0

    def budget(amount):
        nonlocal work
        work += amount
        if work > MAX_RASTER_WORK:
            raise ValueError('Snapshot raster work limit exceeded. Reduce resolution or scene complexity.')

    def camera_point(point):
        relative = _sub(point, target)
        return (_dot(relative, right), _dot(relative, up), _dot(relative, forward)+distance)

    def project(point):
        # Clipping intersections can lose low bits at extreme coordinate scales.
        inverse = 1/max(near, min(far, point[2]))
        x = max(-1.0, min(1.0, point[0]*inverse/tangent_x))
        y = max(-1.0, min(1.0, point[1]*inverse/tangent_y))
        return ((x + 1)*width/2, (1 - y)*height/2, inverse)

    light = _unit((-.3, .5, -1), 'light')
    for vertices, indices, color in meshes:
        transformed = [camera_point(point) for point in vertices]
        for offset in range(0, len(indices), 3):
            triangle = [transformed[indices[offset+index]] for index in range(3)]
            edge_a = _sub(triangle[1], triangle[0])
            edge_b = _sub(triangle[2], triangle[0])
            if math.hypot(*edge_a) == 0 or math.hypot(*edge_b) == 0:
                continue
            # Normalize edges first to keep normal construction scale-independent.
            normal = _cross(_unit(edge_a, 'edge'), _unit(edge_b, 'edge'))
            if math.hypot(*normal) < 1e-15:
                continue
            shade = .4 + .6*abs(_dot(_unit(normal, 'normal'), light))
            shaded = bytes(min(255, max(0, round(channel*shade))) for channel in color)
            polygon = _clip(triangle, planes)
            if len(polygon) < 3:
                continue
            projected = [project(point) for point in polygon]
            for index in range(1, len(projected)-1):
                raster_triangles += 1
                _triangle((projected[0], projected[index], projected[index+1]),
                          shaded, pixels, depth, width, height, budget)
    for line in lines:
        transformed = [camera_point(point) for point in line]
        for index in range(1, len(transformed)):
            _line(transformed[index-1], transformed[index], planes, project,
                  pixels, depth, width, height, budget)
    return {'mimeType': 'image/png', 'data': base64.b64encode(_png(pixels, width, height)).decode('ascii'),
            'width': width, 'height': height, 'approximate': True,
            'projection': 'perspective', 'triangleCount': triangle_count,
            'rasterTriangleCount': raster_triangles, 'rasterWork': work,
            'camera': {'target': list(target), 'direction': list(direction),
                       'distance': distance, 'up': list(up), 'fov': fov,
                       'near': near, 'far': far}}
