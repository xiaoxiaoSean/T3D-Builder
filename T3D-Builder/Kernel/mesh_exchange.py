"""Neutral mesh exchange. Coordinates are exact relative to the supplied mesh, not its source CAD."""
import math
import re
import struct
from collections import Counter
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from sketch import ModelError, Q, bounded, number, v, sub, add, mul, dot, cross

MAX_FACES=24000
UNITS={'mm':Q(1),'cm':Q(10),'m':Q(1000),'in':Q('25.4'),'ft':Q('304.8'),'micron':Q('0.001')}

def invalid(message): raise ModelError('INVALID_MESH',message)

def coordinate(raw,scale):
    if isinstance(raw,float):
        if not math.isfinite(raw): invalid('Non-finite binary STL coordinate.')
    elif not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?',raw) or len(raw)>100:
        invalid('Invalid decimal mesh coordinate.')
    return bounded(Q(raw)*scale)

def indexed(tris):
    vertices=[]; faces=[]; index={}
    for tri in tris:
        f=[]
        for point in tri:
            if point not in index: index[point]=len(vertices); vertices.append(point)
            f.append(index[point])
        faces.append(f)
        if len(faces)>MAX_FACES: invalid(f'Mesh exceeds {MAX_FACES} triangles.')
    if not faces: invalid('Mesh contains no triangles.')
    return {'vertices':vertices,'faces':faces}

def read_stl(raw,scale):
    if len(raw)>=84:
        n=struct.unpack_from('<I',raw,80)[0]
        if len(raw)==84+50*n:
            if n>MAX_FACES: invalid('Binary STL has too many triangles.')
            return indexed(tuple(tuple(coordinate(x,scale) for x in point) for point in struct.iter_unpack('<3f',raw[96+50*i:132+50*i])) for i in range(n))
    tokens=raw.decode('ascii').strip().splitlines()
    if len(tokens)<2 or tokens[0].strip().split()[:1]!=['solid'] or tokens[-1].strip().split()[:1]!=['endsolid']:
        invalid('Not a valid ASCII or binary STL.')
    lines=[s.split() for s in tokens[1:-1] if s.strip()]
    if len(lines)%7 or len(lines)//7>MAX_FACES: invalid('Invalid number of ASCII STL facet records.')
    out=[]
    for i in range(0,len(lines),7):
        norm,loop,a,b,c,end,endfacet=lines[i:i+7]
        if len(norm)!=5 or norm[:2]!=['facet','normal'] or loop!=['outer','loop'] or end!=['endloop'] or endfacet!=['endfacet']:
            invalid('Invalid ASCII STL facet structure.')
        if any(len(p)!=4 or p[0]!='vertex' for p in (a,b,c)): invalid('Invalid ASCII STL vertex.')
        out.append(tuple(tuple(coordinate(x,scale) for x in p[1:]) for p in (a,b,c)))
    return indexed(out)

def read_obj_materials(names, directory):
    """Read local MTL diffuse colors while constraining reads to OBJ directory."""
    from pathlib import PurePosixPath
    base = Path(directory).resolve()
    materials = {}
    total = 0
    for name in names:
        pure = PurePosixPath(name)
        if (not name or len(name)>1024 or pure.is_absolute() or '..' in pure.parts
                or any(c in name for c in '\\:%?*"<>|')
                or any(ord(c)<32 or ord(c)==127 for c in name)
                or any(part.endswith((' ', '.')) for part in pure.parts)):
            raise ModelError('INVALID_MATERIAL_PATH','MTL library path must be a safe relative path.',library=name)
        try:
            target=(base / Path(*pure.parts)).resolve()
            target.relative_to(base)
            with target.open('rb') as source:
                raw=source.read(8*1024*1024-total+1)
            total += len(raw)
            if total>8*1024*1024:
                raise ModelError('INVALID_MATERIAL_LIBRARY','MTL libraries exceed 8 MiB.',library=name)
            text=raw.decode('utf-8-sig')
        except ModelError:
            raise
        except (OSError,UnicodeError,ValueError,RuntimeError) as error:
            raise ModelError('INVALID_MATERIAL_PATH','MTL library is unavailable or escapes the OBJ directory.',library=name,reason=str(error)) from error
        current=None
        for line_number,row in enumerate(text.splitlines(),1):
            fields=row.partition('#')[0].split()
            if not fields: continue
            if fields[0]=='newmtl':
                current=' '.join(fields[1:])
                if not current or len(current)>1024:
                    raise ModelError('INVALID_MATERIAL_LIBRARY','Invalid MTL material name.',library=name,line=line_number)
                materials.setdefault(current,None)
            elif fields[0]=='Kd':
                if current is None or len(fields)!=4:
                    raise ModelError('INVALID_MATERIAL_LIBRARY','Kd requires a material and three RGB values.',library=name,line=line_number)
                try:
                    channels=[coordinate(value,Q(1)) for value in fields[1:]]
                    if any(value<0 or value>1 for value in channels): raise ValueError('RGB values outside 0..1')
                except (ModelError,ValueError,ZeroDivisionError) as error:
                    raise ModelError('INVALID_MATERIAL_LIBRARY','Invalid MTL diffuse RGB values.',library=name,line=line_number) from error
                materials[current]='#'+''.join(f'{int(value*255+Q(1,2)):02X}' for value in channels)
    return materials


def read_obj(raw,scale,path=None):
    points=[]; faces=[]; assignments=[]; libraries=[]; material=None
    for row in raw.decode('utf-8-sig').splitlines():
        content=row.partition('#')[0]; fields=content.split()
        if not fields: continue
        if fields[0]=='v':
            if len(fields)!=4: invalid('OBJ vertex must have three coordinates.')
            points.append(tuple(coordinate(x,scale) for x in fields[1:]))
        elif fields[0]=='f':
            if len(fields)!=4: invalid('OBJ import requires triangulated faces; no automatic n-gon conversion.')
            ids=[int(e.split('/')[0]) for e in fields[1:]]
            if any(x==0 or x < -len(points) or x>len(points) for x in ids): invalid('OBJ face references missing vertices.')
            if len(faces)>=MAX_FACES: invalid(f'Mesh exceeds {MAX_FACES} triangles.')
            faces.append(tuple(points[x-1 if x>0 else x] for x in ids)); assignments.append(material)
        elif fields[0]=='usemtl':
            material=' '.join(fields[1:])
            if not material or len(material)>1024: invalid('OBJ usemtl requires a material name.')
        elif fields[0]=='mtllib':
            from shlex import shlex
            lexer=shlex(content[len('mtllib'):],posix=True); lexer.whitespace_split=True; lexer.commenters=''; lexer.escape=''
            try: names=list(lexer)
            except ValueError as error: raise ModelError('INVALID_MATERIAL_PATH','Invalid quoted MTL library path.') from error
            if not names: raise ModelError('INVALID_MATERIAL_PATH','OBJ mtllib requires a library path.')
            for name in names:
                # Validate independently of whether a path was supplied.
                from pathlib import PurePosixPath
                pure=PurePosixPath(name)
                if not name or pure.is_absolute() or '..' in pure.parts or any(c in name for c in '\\:%?*"<>|') or any(ord(c)<32 or ord(c)==127 for c in name):
                    raise ModelError('INVALID_MATERIAL_PATH','MTL library path must be a safe relative path.',library=name)
                if name not in libraries: libraries.append(name)
                if len(libraries)>64: raise ModelError('INVALID_MATERIAL_LIBRARY','OBJ supports at most 64 MTL libraries.')
    result=indexed(faces)
    if libraries or any(name is not None for name in assignments):
        materials=read_obj_materials(libraries,Path(path).parent) if path is not None else {}
        for name in assignments:
            if name is not None: materials.setdefault(name,None)
        result['appearance']={'materials':materials,'faceMaterials':assignments}
        colors={materials[name] if name is not None else None for name in assignments}
        if len(colors)==1 and None not in colors: result['appearance']['color']=next(iter(colors))
    return result

def read_3mf(path):
    """Flatten core instances with exact row-vector placements in model units.

    Unit conversion follows placement, including all translations. Appearance
    remains outside the geometry-only vertices/faces contract used by callers.
    """
    from zipfile import BadZipFile
    from urllib.parse import unquote, urlsplit
    from posixpath import normpath

    ns = '{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}'
    max_depth = 128
    identity = tuple(Q(x) for x in (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0))

    def xml(raw):
        text = raw.decode('utf-8-sig')
        if re.search(r'<!\s*(?:DOCTYPE|ENTITY)', text, re.I):
            invalid('XML declarations of entities are not permitted.')
        return ET.fromstring(text)

    def checked(value):
        try:
            return bounded(value)
        except ModelError as error:
            invalid(f'3MF value exceeds supported rational range: {error}')

    def exact(value):
        try:
            return coordinate(value, Q(1))
        except ModelError as error:
            invalid(f'Invalid 3MF coordinate/transform: {error}')

    def integer(value, positive=False):
        if value is None or len(value) > 10 or not re.fullmatch(r'\+?[0-9]+', value):
            invalid('Invalid 3MF resource ID or vertex index.')
        result = int(value)
        if result > 2147483647 or (positive and result == 0):
            invalid('3MF resource ID or index is outside the supported range.')
        return result

    def determinant(matrix):
        a, b, c, d, e, f, g, h, i = matrix[:9]
        return checked(a * (e*i - f*h) - b * (d*i - f*g) + c * (d*h - e*g))

    def transform(element):
        raw = element.get('transform')
        if raw is None:
            return identity
        values = raw.split()
        if len(values) != 12:
            invalid('3MF transforms require exactly 12 decimal values.')
        matrix = tuple(exact(value) for value in values)
        if not determinant(matrix):
            invalid('Singular 3MF transform.')
        return matrix

    def compose(child, parent):
        # Row-vector affine product. Row four contains the translation.
        linear = tuple(checked(sum(child[3*r+k] * parent[3*k+c] for k in range(3)))
                       for r in range(3) for c in range(3))
        translation = tuple(checked(parent[9+c] + sum(child[9+k] * parent[3*k+c]
                                                     for k in range(3)))
                            for c in range(3))
        return linear + translation

    try:
        with ZipFile(path) as archive:
            names = archive.namelist()
            if len(names) > MAX_FACES or len(set(names)) != len(names):
                invalid('3MF package has too many entries or duplicate part names.')
            rel = archive.getinfo('_rels/.rels')
            if rel.file_size > 65536:
                invalid('3MF package relationships are too large.')
            rels = xml(archive.read(rel))
            relns = '{http://schemas.openxmlformats.org/package/2006/relationships}'
            if rels.tag != relns + 'Relationships':
                invalid('Invalid 3MF package relationship namespace.')
            roots = [r for r in rels if r.tag == relns + 'Relationship'
                     and r.get('Type') == 'http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel'
                     and r.get('TargetMode', 'Internal') == 'Internal']
            if len(roots) != 1:
                invalid('3MF must have one internal model relationship.')
            target = urlsplit(roots[0].attrib['Target'])
            part = unquote(target.path)
            if (target.scheme or target.netloc or target.query or target.fragment
                    or '\\' in part or '\x00' in part or '..' in part.split('/')):
                invalid('Invalid 3MF model part path.')
            entry = archive.getinfo(normpath(part.lstrip('/')))
            if entry.file_size > 8*1024*1024:
                invalid('3MF model XML exceeds 8 MiB.')
            root = xml(archive.read(entry))
    except (BadZipFile, ET.ParseError, KeyError, UnicodeError, ValueError, RuntimeError,
            NotImplementedError, EOFError) as error:
        invalid(f'Invalid 3MF package: {error}')

    scale = UNITS.get({'millimeter': 'mm', 'centimeter': 'cm', 'meter': 'm',
                       'inch': 'in', 'foot': 'ft', 'micron': 'micron'}.get(root.get('unit', 'millimeter')))
    if root.tag != ns + 'model' or scale is None or root.get('requiredextensions', '').strip():
        invalid('Unsupported 3MF core model/unit/required extension.')
    resource_nodes = root.findall(ns + 'resources')
    build_nodes = root.findall(ns + 'build')
    if len(resource_nodes) != 1 or len(build_nodes) != 1:
        invalid('3MF requires one resources element and one build element.')
    resources, build_items = resource_nodes[0], build_nodes[0]
    if len(resources) > MAX_FACES:
        invalid('3MF has too many resources.')
    objects = {}
    material_groups = {}
    material_total = 0
    for resource in resources:
        if resource.tag == ns + 'basematerials':
            group_id = integer(resource.get('id'), positive=True)
            if group_id in material_groups:
                invalid('3MF material resource IDs must be unique.')
            entries = []
            for base in resource:
                if base.tag != ns + 'base':
                    invalid('Unsupported 3MF base-material resource entry.')
                color = base.get('displaycolor')
                if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?', color):
                    invalid('Invalid 3MF base-material display color.')
                if len(color) == 9 and color[-2:].upper() != 'FF':
                    invalid('3MF material alpha is unsupported by the mesh appearance schema.')
                name = base.get('name')
                if name is None or len(name) > 1024:
                    invalid('Invalid 3MF base-material name.')
                if len(entries) >= MAX_FACES:
                    invalid('3MF base-material group exceeds the resource limit.')
                entries.append((name, color[:7].upper()))
            material_total += len(entries)
            if material_total > MAX_FACES:
                invalid('3MF base materials exceed the resource limit.')
            material_groups[group_id] = entries
        elif resource.tag in (ns + 'colorgroup', ns + 'texture2dgroup', ns + 'compositematerials', ns + 'multiproperties'):
            invalid('Unsupported 3MF color, texture, composite, or multi-property resource form.')
    def property_name(element, pid_key, index_key):
        pid = element.get(pid_key)
        index = element.get(index_key)
        if pid is None and index is None:
            return None
        if pid is None or index is None:
            invalid('3MF material assignment requires both property group and index.')
        group_id = integer(pid, positive=True)
        material_index = integer(index)
        group = material_groups.get(group_id)
        if group is None or material_index >= len(group):
            invalid('3MF material assignment references an unsupported group or missing index.')
        name, color = group[material_index]
        key = f'3mf:{group_id}:{material_index}:{name}'
        appearance_materials[key] = color
        return key
    appearance_materials = {}
    resource_ids = set()
    source_vertices = source_faces = component_count = 0
    for obj in resources:
        resource_id = integer(obj.get('id'), positive=True)
        if resource_id in resource_ids:
            invalid('3MF resource IDs must be unique.')
        resource_ids.add(resource_id)
        if obj.tag != ns + 'object':
            continue
        meshes = obj.findall(ns + 'mesh')
        groups = obj.findall(ns + 'components')
        if len(meshes) + len(groups) != 1:
            invalid('3MF objects require exactly one mesh or components element.')
        if groups:
            if obj.get('pid') is not None or obj.get('pindex') is not None:
                invalid('3MF component objects cannot define base-material properties.')
            if not len(groups[0]):
                invalid('3MF component objects must contain components.')
            children = []
            for component in groups[0]:
                if component.tag != ns + 'component':
                    invalid('Invalid 3MF component element.')
                component_count += 1
                if component_count > MAX_FACES:
                    invalid('3MF has too many component references.')
                if any(key.rsplit('}', 1)[-1] == 'path' for key in component.attrib):
                    invalid('Cross-part 3MF component references require an unsupported extension.')
                children.append((integer(component.get('objectid'), positive=True), transform(component)))
            objects[resource_id] = (None, children)
            continue
        if obj.get('type', 'model') != 'model':
            invalid('3MF import supports model mesh objects only.')
        mesh = meshes[0]
        vs, ts = mesh.findall(ns + 'vertices'), mesh.findall(ns + 'triangles')
        if len(vs) != 1 or len(ts) != 1 or not len(vs[0]) or not len(ts[0]):
            invalid('Missing or duplicate 3MF mesh data.')
        source_vertices += len(vs[0])
        source_faces += len(ts[0])
        if source_vertices > 3*MAX_FACES or source_faces > MAX_FACES:
            invalid('3MF source mesh exceeds vertex or triangle limits.')
        points = []
        for vertex in vs[0]:
            if vertex.tag != ns + 'vertex' or any(k not in vertex.attrib for k in 'xyz'):
                invalid('Invalid 3MF vertex.')
            points.append(tuple(exact(vertex.attrib[k]) for k in 'xyz'))
        object_default = property_name(obj, 'pid', 'pindex')
        if obj.get('pindex') is not None and obj.get('pid') is None:
            invalid('3MF object pindex requires pid.')
        faces = []
        face_materials = []
        for triangle in ts[0]:
            if triangle.tag != ns + 'triangle':
                invalid('Invalid 3MF triangle element.')
            face = tuple(integer(triangle.get(k)) for k in ('v1', 'v2', 'v3'))
            if any(i >= len(points) for i in face):
                invalid('Invalid 3MF triangle index.')
            if triangle.get('p1') is not None and triangle.get('pid') is None:
                invalid('3MF triangle p1 requires pid.')
            first_material = property_name(triangle, 'pid', 'p1') or object_default
            second_material = property_name(triangle, 'pid', 'p2') or first_material
            third_material = property_name(triangle, 'pid', 'p3') or first_material
            if second_material != first_material or third_material != first_material:
                invalid('3MF base materials cannot form per-vertex color gradients.')
            face_materials.append(first_material)
            faces.append(face)
        objects[resource_id] = ((points, faces, face_materials, object_default), [])

    # Postorder validates unused resources too, and bounds DAG expansion before
    # allocating flattened instances. Iterative traversal avoids recursion limits.
    state = {}
    counts = {}
    depths = {}
    for start in objects:
        if state.get(start) == 2:
            continue
        stack = [(start, False)]
        while stack:
            object_id, exiting = stack.pop()
            if object_id not in objects:
                invalid('3MF component references a missing object.')
            geometry, children = objects[object_id]
            if exiting:
                depth = 1 + max((depths[child] for child, _ in children), default=0)
                count = len(geometry[1]) if geometry is not None else sum(counts[child] for child, _ in children)
                if depth > max_depth or count > MAX_FACES:
                    invalid('3MF hierarchy exceeds depth or expanded triangle limits.')
                depths[object_id], counts[object_id] = depth, count
                state[object_id] = 2
                continue
            if state.get(object_id) == 1:
                invalid('3MF component hierarchy contains a cycle.')
            if state.get(object_id) == 2:
                continue
            state[object_id] = 1
            stack.append((object_id, True))
            stack.extend((child, False) for child, _ in reversed(children))

    instances = []
    face_count = 0
    for item in build_items:
        if item.tag in (ns + 'metadata', ns + 'metadatagroup'):
            continue
        if item.tag != ns + 'item':
            invalid('Invalid 3MF build item.')
        if any(key.rsplit('}', 1)[-1] == 'path' for key in item.attrib):
            invalid('Cross-part 3MF build references require an unsupported extension.')
        object_id = integer(item.get('objectid'), positive=True)
        if object_id not in objects:
            invalid('3MF build item references a missing object.')
        face_count += counts[object_id]
        if face_count > MAX_FACES or len(instances) >= MAX_FACES:
            invalid('3MF build exceeds instance or expanded triangle limits.')
        item_default = property_name(item, 'pid', 'pindex')
        if item.get('pindex') is not None and item.get('pid') is None:
            invalid('3MF build-item pindex requires pid.')
        instances.append((object_id, transform(item), item_default))

    def triangles():
        stack = list(reversed(instances))
        while stack:
            object_id, placement, item_default = stack.pop()
            geometry, children = objects[object_id]
            if geometry is None:
                stack.extend((child, compose(local, placement), item_default) for child, local in reversed(children))
                continue
            points, faces, face_materials, object_default = geometry
            placed = {}
            mirrored = determinant(placement) < 0
            for face_index, face in enumerate(faces):
                triangle = []
                for index in reversed(face) if mirrored else face:
                    if index not in placed:
                        point = points[index]
                        placed[index] = tuple(checked(checked(placement[9+c] + sum(
                            point[k] * placement[3*k+c] for k in range(3))) * scale)
                            for c in range(3))
                    triangle.append(placed[index])
                flat_materials.append(face_materials[face_index] or object_default or item_default)
                yield tuple(triangle)
    flat_materials = []
    result = indexed(triangles())
    if any(name is not None for name in flat_materials):
        result['appearance'] = {'materials': appearance_materials, 'faceMaterials': flat_materials}
        colors = {appearance_materials[name] if name is not None else None for name in flat_materials}
        if len(colors) == 1 and None not in colors:
            result['appearance']['color'] = next(iter(colors))
    return result

def import_mesh(path,fmt,unit):
    if Path(path).stat().st_size>8*1024*1024: invalid('Mesh file exceeds 8 MiB.')
    if fmt=='3mf':
        if unit is not None: invalid('3MF takes units from its source model.')
        try: return read_3mf(path)
        except (UnicodeError,ValueError,RuntimeError) as e: invalid(str(e))
    if unit not in UNITS: raise ModelError('UNIT_REQUIRED','Choose the source mesh unit: mm, cm, m, in, ft or micron.')
    raw=Path(path).read_bytes()
    try: return read_stl(raw,UNITS[unit]) if fmt=='stl' else read_obj(raw,UNITS[unit],path)
    except (UnicodeError,ValueError,struct.error) as e: invalid(str(e))

def build(spec):
    data=spec['mesh']; vertices,faces=data['vertices'],data['faces']
    if not 0<len(faces)<=MAX_FACES or not 0<len(vertices)<=3*len(faces): invalid('Invalid mesh limits.')
    def literal(value):
        try:
            if type(value) is not int and (not isinstance(value,str) or not re.fullmatch(r'-?[0-9]+(?:/[1-9][0-9]*)?',value) or len(value)>155): invalid('Mesh vertices require exact literals.')
            return bounded(Q(value))
        except (ValueError,ZeroDivisionError): invalid('Invalid exact mesh coordinate.')
    pts=[]
    for p in vertices:
        if not isinstance(p,list) or len(p)!=3: invalid('Mesh vertices require XYZ.')
        pts.append(tuple(literal(x) for x in p))
    if len(set(pts))!=len(pts): invalid('Mesh has duplicate vertex IDs for identical coordinates.')
    edges=Counter(); area=Counter(); det=Q(0); bad=0; triangles=set(); repeated=False
    for f in faces:
        if not isinstance(f,list) or len(f)!=3 or any(type(i) is not int or not 0<=i<len(pts) for i in f): invalid('Invalid triangle index.')
        key=tuple(sorted(f)); repeated |= key in triangles; triangles.add(key)
        i,j,k=f; a,b,c=(pts[x] for x in f); n=cross(sub(b,a),sub(c,a)); sq=dot(n,n)
        if not sq: bad+=1
        else: area[sq]+=1
        det+=dot(a,cross(b,c)); edges.update(((i,j),(j,k),(k,i)))
    closed=bool(edges) and not bad and not repeated and all(i!=j and n==edges[j,i]==1 for (i,j),n in edges.items())
    result={'sourceKind':'mesh','vertices':pts,'faces':faces,'areaTerms':area,'signedVolume':det/6,'closed':closed,'degenerateFaceCount':bad}
    if 'appearance' in data:
        appearance=data['appearance']
        if not isinstance(appearance,dict) or set(appearance)-{'materials','faceMaterials','color'}:
            invalid('Invalid mesh appearance data.')
        materials=appearance.get('materials'); assignments=appearance.get('faceMaterials')
        if not isinstance(materials,dict) or not isinstance(assignments,list) or len(assignments)!=len(faces):
            invalid('Mesh appearance requires a material map and one assignment per face.')
        if any(not isinstance(name,str) or not name or len(name)>1024 or (color is not None and (not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color))) for name,color in materials.items()):
            invalid('Invalid mesh material map.')
        if any(name is not None and (not isinstance(name,str) or name not in materials) for name in assignments):
            invalid('Face references an undefined mesh material.')
        result['appearance']={'materials':{name:(color.upper() if color else None) for name,color in materials.items()},'faceMaterials':list(assignments)}
        colors={materials[name] if name is not None else None for name in assignments}
        if len(colors)==1 and None not in colors: result['appearance']['color']=next(iter(colors)).upper()
    return result

def measure(mesh,points=None):
    ps=mesh['vertices'] if points is None else points
    result={'sourceKind':'mesh','triangleCount':len(mesh['faces']),'closedOrientedEdges':mesh['closed'],'degenerateFaceCount':mesh['degenerateFaceCount'],
            'bounds':{'min':tuple(map(min,zip(*ps))),'max':tuple(map(max,zip(*ps)))}}
    rational=Q(0); terms=[]
    for rad,n in sorted(mesh['areaTerms'].items()):
        x,y=math.isqrt(rad.numerator),math.isqrt(rad.denominator)
        if x*x==rad.numerator and y*y==rad.denominator: rational+=Q(n*x,2*y)
        else: terms.append({'factor':Q(n,2),'sqrt':rad})
    result['areaMm2']=rational if not terms else {'constant':rational,'terms':terms}
    if mesh['closed']:
        result['signedVolumeMm3']=mesh['signedVolume']
        result['volumeInterpretation']='oriented_surface_integral_not_a_self_intersection_or_solid_validity_certificate'
    return result


def transform(source,spec,params):
    from assembly import point
    from sketch import framespec, BASE, json_exact
    frame=framespec(spec['placement'],params) if 'placement' in spec else BASE['XY']
    scale=number(spec.get('scale',1),params)
    if scale<=0: raise ModelError('INVALID_PARAMETER','Mesh scale must be positive.')
    if any(key not in ('sourceId','placement','scale','reverseWinding') for key in spec):
        raise ModelError('INVALID_ARGUMENT','Unsupported mesh transform option.')
    flip=spec.get('reverseWinding',False)
    if type(flip) is not bool: raise ModelError('INVALID_ARGUMENT','reverseWinding must be true or false.')
    p=[point(frame,mul(x,scale)) for x in source['vertices']]
    fs=[f[::-1] for f in source['faces']] if flip else source['faces']
    data={'vertices':p,'faces':fs}
    if 'appearance' in source: data['appearance']=source['appearance']
    return build({'mesh':json_exact(data)})


def export_3mf(path, objects):
    """Write presentation meshes in millimeters, with assembly placements baked in.

    Native shapes use presentation.mesh at the same deviation as presentation.obj.
    Core model objects require closed, consistently oriented triangle meshes.
    Geometry and material inputs are never modified or promoted to exact solids.
    """
    from assembly import point
    from presentation import mesh
    from sketch import json_exact
    from io import BytesIO
    from os import replace
    from tempfile import NamedTemporaryFile
    from zipfile import ZIP_DEFLATED

    core = 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
    model = ET.Element('model', {
        'xmlns': core, 'unit': 'millimeter',
        '{http://www.w3.org/XML/1998/namespace}lang': 'und',
    })
    resources = ET.SubElement(model, 'resources')
    materials = ET.SubElement(resources, 'basematerials', id='1')
    build_items = ET.SubElement(model, 'build')
    colors = {}
    def color_index(value):
        if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?', value):
            invalid('3MF color must be #RRGGBB or #RRGGBBAA.')
        normalized = value.upper() if len(value) == 9 else value.upper() + 'FF'
        if normalized not in colors:
            colors[normalized] = len(colors)
            ET.SubElement(materials, 'base', name='rgb_' + normalized[1:], displaycolor=normalized)
        return colors[normalized]

    face_count = 0
    for object_id, (shape, frame, color) in enumerate(objects, 2):
        default_color = color_index(color)
        if shape.get('sourceKind') == 'mesh':
            vertices, faces = shape['vertices'], shape['faces']
            appearance = shape.get('appearance')
            if appearance:
                material_colors = appearance['materials']
                face_colors = [material_colors.get(name) if name is not None else None
                               for name in appearance['faceMaterials']]
            else:
                face_colors = [None] * len(faces)
        else:
            rendered = mesh(shape, .01)
            vertices = rendered['vertices']
            triangles = rendered['triangles']
            if len(triangles) % 3:
                invalid('3MF requires triangulated presentation geometry.')
            faces = [triangles[i:i + 3] for i in range(0, len(triangles), 3)]
            face_colors = [None] * len(faces)
        if len(face_colors) != len(faces):
            invalid('3MF face colors must match the triangle count.')
        face_color_indices = [color_index(value) if value is not None else default_color for value in face_colors]
        face_count += len(faces)
        if not faces or face_count > MAX_FACES:
            invalid(f'3MF requires 1 to {MAX_FACES} triangles in total.')
        points = []
        for vertex in vertices:
            if len(vertex) != 3:
                invalid('3MF vertices require XYZ.')
            placed = point(frame, vertex) if frame is not None else vertex
            try:
                # Validate the serialized coordinates, including export precision loss.
                encoded = tuple(format(float(value), '.17g') for value in placed)
                points.append(tuple(coordinate(value, Q(1)) for value in encoded))
            except (ValueError, TypeError, OverflowError):
                invalid('3MF vertices require finite numeric coordinates.')
        for face in faces:
            if len(face) != 3 or any(type(i) is not int or not 0 <= i < len(points) for i in face):
                invalid('Invalid 3MF triangle index.')
        # Display tessellation repeats face vertices. Core manifold edges share IDs.
        welded = indexed(tuple(points[i] for i in face) for face in faces)
        checked = build({'mesh': json_exact(welded)})
        if not checked['closed'] or checked['signedVolume'] <= 0:
            invalid('3MF model meshes require closed, outward-oriented triangles with positive volume.')
        obj = ET.SubElement(resources, 'object', {
            'id': str(object_id), 'type': 'model', 'pid': '1',
            'pindex': str(default_color), 'name': f'component_{object_id - 1}',
        })
        mesh_xml = ET.SubElement(obj, 'mesh')
        vertices_xml = ET.SubElement(mesh_xml, 'vertices')
        for vertex in welded['vertices']:
            ET.SubElement(vertices_xml, 'vertex', {
                axis: format(float(value), '.17g') for axis, value in zip('xyz', vertex)
            })
        triangles_xml = ET.SubElement(mesh_xml, 'triangles')
        for face, material_index in zip(welded['faces'], face_color_indices):
            attributes = {key: str(index) for key, index in zip(('v1', 'v2', 'v3'), face)}
            if material_index != default_color:
                attributes.update(pid='1', p1=str(material_index), p2=str(material_index), p3=str(material_index))
            ET.SubElement(triangles_xml, 'triangle', attributes)
        ET.SubElement(build_items, 'item', objectid=str(object_id))
    if not face_count:
        raise ModelError('NO_SOLID', 'Select at least one object for 3MF export.')

    model_xml = ET.tostring(model, encoding='utf-8', xml_declaration=True)
    if len(model_xml) > 8 * 1024 * 1024:
        invalid('3MF model XML exceeds 8 MiB.')
    content_types = ET.Element('Types', xmlns='http://schemas.openxmlformats.org/package/2006/content-types')
    ET.SubElement(content_types, 'Default', Extension='rels', ContentType='application/vnd.openxmlformats-package.relationships+xml')
    ET.SubElement(content_types, 'Default', Extension='model', ContentType='application/vnd.ms-package.3dmanufacturing-3dmodel+xml')
    relationships = ET.Element('Relationships', xmlns='http://schemas.openxmlformats.org/package/2006/relationships')
    ET.SubElement(relationships, 'Relationship', {
        'Id': 'rel0', 'Type': 'http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel',
        'Target': '/3D/3dmodel.model',
    })
    package = BytesIO()
    with ZipFile(package, 'w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', ET.tostring(content_types, encoding='utf-8', xml_declaration=True))
        archive.writestr('_rels/.rels', ET.tostring(relationships, encoding='utf-8', xml_declaration=True))
        archive.writestr('3D/3dmodel.model', model_xml)
    # Publish only a fully written package, preserving an existing file on failure.
    destination = Path(path)
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, suffix='.3mf', delete=False) as output:
            temporary = Path(output.name)
            output.write(package.getvalue())
        replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
