"""PES 2017 face folder -> PES 2021 face folder."""
import base64, copy, hashlib, math, os, re, struct, sys, tempfile, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'lib'))
import Cpk, FmdlFile, Ftex, ModelFile, Pes17Face

TEMPLATE = os.path.join(HERE, 'template')
ASSET_DIR = '/Assets/pes16/model/character/face/real/%s/sourceimages/'
F = FmdlFile.FmdlFile


def read(path):
    with open(path, 'rb') as stream:
        return stream.read()


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as stream:
        stream.write(data)


def unzlib(data):
    """Some PES 17 files are zlib-wrapped ('WESYS' header)."""
    return zlib.decompress(data[16:]) if data[3:8] == b'WESYS' else data


def flat_dds(r, g, b, a):
    """A tiny single-colour DXT5 texture."""
    color = (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)
    block = struct.pack('<BB6xHH4x', a, a, color, color)
    header = struct.pack('<4s7I44x2I4s5I5I', b'DDS ', 124, 0x81007, 4, 4, 16, 0, 0,
                         32, 4, b'DXT5', 0, 0, 0, 0, 0, 0x1000, 0, 0, 0, 0)
    return header + block


def write_fpk(path, files):
    names = [name.encode() for name, _ in files]
    string_at = 0x30 + 48 * len(files)
    data_at = (string_at + sum(len(n) + 1 for n in names) + 15) & ~15
    entries, strings, body = b'', b'', b''
    for name, (_, data) in zip(names, files):
        entries += struct.pack('<4Q', data_at + len(body), len(data), string_at + len(strings), len(name))
        entries += hashlib.md5(name).digest()
        strings += name + b'\0'
        body += data + bytes(-len(data) % 16)
    out = bytearray(data_at) + body
    out[:10] = b'foxfpk\0win'
    struct.pack_into('<I', out, 10, len(out))
    struct.pack_into('<II', out, 0x20, 2, len(files))
    out[0x30:string_at + len(strings)] = entries + strings
    write(path, bytes(out))


def load_templates():
    bones, materials, meshes = {}, {}, {}
    for name in ('face_high.fmdl', 'hair_high.fmdl'):
        fmdl = F()
        fmdl.readFile(os.path.join(TEMPLATE, name))
        for bone in fmdl.bones:
            bones.setdefault(bone.name, bone)
        for mesh in fmdl.meshes:
            key = mesh.materialInstance.name
            materials.setdefault(key, mesh.materialInstance)
            meshes.setdefault(key, mesh)
    return bones, materials, meshes


def vec(x, y, z, w=1.0):
    return F.Vector4(x, y, z, w)


def unit(x, y, z):
    length = math.sqrt(x * x + y * y + z * z) or 1.0
    return (x / length, y / length, z / length)


def computed_normals(mesh):
    sums = {id(v): [0.0, 0.0, 0.0] for v in mesh.vertices}
    for face in mesh.faces:
        a, b, c = [v.position for v in face.vertices]
        u = (b.x - a.x, b.y - a.y, b.z - a.z)
        w = (c.x - a.x, c.y - a.y, c.z - a.z)
        n = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
        for v in face.vertices:
            for i in range(3):
                sums[id(v)][i] += n[i]
    return sums


def convert_mesh(source, material, alpha, shadow, bones, used_bones):
    group = F.BoneGroup()
    mapped = []  # PES 17 bone index -> PES 21 bone
    for bone in (source.boneGroup.bones if source.boneGroup else []):
        target = bones.get(bone.name, bones['sk_head'])
        mapped.append(target)
        if target not in group.bones:
            group.bones.append(target)
    if not group.bones:
        group.bones.append(bones['sk_head'])
    used_bones.update(b.name for b in group.bones)

    normals = computed_normals(source)
    lookup, vertices = {}, []
    for old in source.vertices:
        new = F.Vertex()
        new.position = F.Vector3(old.position.x, old.position.y, old.position.z)
        n = (old.normal.x, old.normal.y, old.normal.z) if old.normal else unit(*normals[id(old)])
        new.normal = vec(*n)
        if old.tangent:
            new.tangent = vec(old.tangent.x, old.tangent.y, old.tangent.z)
        else:
            new.tangent = vec(*unit(n[2], 0.0, -n[0]))
        uv = old.uv[0] if old.uv else None
        new.uv = [F.Vector2(uv.u, uv.v) if uv else F.Vector2(0.0, 0.0)]
        weights = {}
        items = old.boneMapping.items() if old.boneMapping else []
        for index, weight in items:
            if weight > 0:
                bone = mapped[index]
                weights[bone] = weights.get(bone, 0.0) + weight
        new.boneMapping = weights or {group.bones[0]: 1.0}
        lookup[id(old)] = new
        vertices.append(new)

    mesh = F.Mesh()
    mesh.vertices = vertices
    # PES 21 uses the opposite triangle winding
    mesh.faces = [F.Face(*[lookup[id(v)] for v in reversed(f.vertices)]) for f in source.faces]
    mesh.boneGroup = group
    mesh.materialInstance = material
    mesh.alphaEnum, mesh.shadowEnum = alpha, shadow
    fields = F.VertexFields()
    fields.hasNormal = fields.hasTangent = fields.hasBoneMapping = True
    fields.uvCount = 1
    fields.uvEqualities = {0: []}
    mesh.vertexFields = fields
    return mesh


def split_by_bones(mesh, limit=32):
    """FMDL meshes can address at most 32 bones each."""
    if len(mesh.boneGroup.bones) <= limit:
        return [mesh]
    chunks = []  # [bones, faces]
    for face in mesh.faces:
        needed = {b for v in face.vertices for b in v.boneMapping}
        for chunk in chunks:
            if len(chunk[0] | needed) <= limit:
                chunk[0] |= needed
                chunk[1].append(face)
                break
        else:
            chunks.append([set(needed), [face]])
    parts = []
    for used, faces in chunks:
        part = copy.copy(mesh)
        part.faces = faces
        part.vertices = list(dict.fromkeys(v for f in faces for v in f.vertices))
        part.boneGroup = F.BoneGroup()
        part.boneGroup.bones = [b for b in mesh.boneGroup.bones if b in used]
        parts.append(part)
    return parts


def save_fmdl(meshes, bones, used_bones):
    fmdl = F()
    fmdl.bones = [bone for name, bone in bones.items() if name in used_bones]
    for bone in fmdl.bones:
        if bone.parent not in fmdl.bones:
            bone.parent = None
        bone.children = [c for c in bone.children if c in fmdl.bones]
    fmdl.meshes = meshes
    for mesh in meshes:
        if mesh.materialInstance not in fmdl.materialInstances:
            fmdl.materialInstances.append(mesh.materialInstance)
    root = F.MeshGroup()
    root.name, root.visible, root.parent, root.children = 'MESH_ROOT', True, None, []
    root.meshes = list(meshes)
    p = [v.position for m in meshes for v in m.vertices]
    root.boundingBox = F.BoundingBox(
        vec(min(v.x for v in p), min(v.y for v in p), min(v.z for v in p)),
        vec(max(v.x for v in p), max(v.y for v in p), max(v.z for v in p)))
    fmdl.meshGroups = [root]
    fmdl.precomputeVertexEncoding()
    with tempfile.TemporaryDirectory() as folder:
        temp = os.path.join(folder, 'mesh.fmdl')
        fmdl.writeFile(temp)
        return read(temp)


def is_hair_entry(entry, root):
    path = os.path.relpath(entry.modelPath, root).lower()
    return str(entry.entryType).lower() == 'hair' or 'hair' in path


def find_models(source_dir, log):
    """face.xml entries, plus hair found on disk when face.xml lists no hair."""
    loaded = Pes17Face.loadEntries(source_dir, True)
    root = loaded.directory
    low_detail = re.compile(r'hair_(d|mid|low)(_|\.)', re.I)
    entries = [e for e in loaded.entries if e.listed]
    others = [e for e in loaded.entries
              if not e.listed and not low_detail.search(os.path.basename(e.modelPath))]
    if not entries:  # no usable face.xml
        entries = others
    elif not any(is_hair_entry(e, root) for e in entries):
        found = [e for e in others if is_hair_entry(e, root)]
        for e in found:
            log('face.xml lists no hair, adding %s' % os.path.relpath(e.modelPath, root))
        entries += found
    if not any(is_hair_entry(e, root) for e in entries):
        log('WARNING: no hair model found in this folder')
    loaded.entries = entries
    return loaded


def convert(source_dir, output_root, face_id, log=print):
    face_id = str(face_id).strip()
    if not re.fullmatch(r'\d{1,10}', face_id):
        raise ValueError('The player ID must be digits only.')
    loaded = find_models(source_dir, log)
    if not loaded.entries:
        raise ValueError('No PES 17 .model files found in: %s' % source_dir)

    parser = ModelFile.ParserSettings()
    parser.strictParsing = False
    parser.ignoreParserWarnings = True
    models = []
    for entry in loaded.entries:
        if str(entry.entryType).lower() == 'eye' or os.path.basename(entry.modelPath).lower().startswith('oral'):
            log('Skipped %s (eyes/mouth stay the game default)' % os.path.basename(entry.modelPath))
            continue
        models.append((entry, ModelFile.readModelFile(entry.modelPath, parser)[0]))
    names = {mesh.material for _, model in models for mesh in model.meshes}

    out_dir = os.path.join(output_root, face_id)
    texture_dir = os.path.join(out_dir, 'sourceimages', '#windx11')
    directory = ASSET_DIR % face_id
    bones, materials, templates = load_templates()
    written = {}

    def texture(name, source, color_space, fallback):
        if name not in written:
            data = unzlib(read(source)) if source and source.lower().endswith('.dds') else None
            try:
                ftex = Ftex.ddsToFtexBuffer(data or flat_dds(*fallback), color_space)
            except Exception as error:
                log('WARNING: %s could not be converted (%s), using a flat colour' % (source, error))
                ftex = Ftex.ddsToFtexBuffer(flat_dds(*fallback), color_space)
            write(os.path.join(texture_dir, name + '.ftex'), ftex)
            written[name] = source
            log('Texture %s.ftex <- %s' % (name, os.path.relpath(source, source_dir) if source else 'flat colour'))

    def material(template, name, own):
        result = copy.copy(materials[template])
        result.name = name
        result.textures = []
        for role, old in materials[template].textures:
            new = F.Texture()
            new.filename, new.directory = old.filename, old.directory
            if role in own:
                new.filename, new.directory = own[role] + '.dds', directory
            elif '/face/real/' in old.directory:
                new.directory = directory
            result.textures.append((role, new))
        return result

    cache = {}
    face_meshes, hair_meshes = [], []
    face_bones, hair_bones = set(), set()
    skin = None
    # face models first, so the skin textures come from the face material
    models.sort(key=lambda item: is_hair_entry(item[0], loaded.directory))
    for entry, model in models:
        is_hair = is_hair_entry(entry, loaded.directory)
        resolver = Pes17Face.MaterialResolver(entry, names)
        for mesh in model.meshes:
            lower = mesh.material.lower()
            textures = resolver.textureSetFor(mesh.material)
            if 'eyelash' in lower:
                key, alpha, shadow = 'fox_eyelash_mat', 112, 0
                if key not in cache:
                    cache[key] = material(key, key, {})
            elif 'occlusion' in lower:
                key, alpha, shadow = 'fox_eyeOcclusion_mat', 112, 37
                if key not in cache:
                    cache[key] = material(key, key, {})
            elif lower in ('face_phong', 'head_phong') or (not is_hair and 'hair' not in lower):
                key, alpha, shadow = 'skin', 0, 0
                if skin is None:
                    texture('face_bsm_alp', textures.color, 'SRGB', (150, 110, 90, 255))
                    texture('face_nrm', textures.normal, 'NORMAL', (128, 128, 255, 128))
                    texture('face_srm', textures.specular, 'LINEAR', (60, 150, 0, 255))
                    skin = cache[key] = material('fox_skin_mat', 'fox_skin_mat', {})
            else:
                color = textures.color
                key = 'hair:%s' % color
                alpha, shadow = 160, 0
                if key not in cache:
                    number = sum(k.startswith('hair:') for k in cache)
                    base = 'hair_parts' if number == 0 else 'hair%d_parts' % number
                    texture(base + '_bsm_alp', color, 'SRGB', (40, 30, 25, 255))
                    texture(base + '_srm', textures.specular, 'LINEAR', (40, 160, 0, 255))
                    texture(base + '_nrm', textures.normal, 'NORMAL', (128, 128, 255, 128))
                    texture(base + '_trm', None, 'LINEAR', (60, 40, 30, 255))
                    cache[key] = material('fox_hair_transfer_mat', 'hair_mat_%d' % number, {
                        'Base_Tex_SRGB': base + '_bsm_alp', 'Base_Tex_2_SRGB': base + '_bsm_alp',
                        'NormalMap_Tex_NRM': base + '_nrm', 'SpecularMap_Tex_LIN': base + '_srm',
                        'RoughnessMap_Tex_LIN': base + '_srm', 'Translucent_Tex_LIN': base + '_trm'})
            target, used = (hair_meshes, hair_bones) if is_hair else (face_meshes, face_bones)
            target.extend(split_by_bones(convert_mesh(mesh, cache[key], alpha, shadow, bones, used)))

    if not face_meshes:
        raise ValueError('No face meshes found.')
    for name in ('face_trm', 'eye_occlusion_alp'):
        write(os.path.join(texture_dir, name + '.ftex'), read(os.path.join(TEMPLATE, name + '.ftex')))

    files = []
    xml = loaded.xmlPath and read(loaded.xmlPath).decode('utf-8', 'ignore')
    dif = xml and re.search(r'<dif[^>]*>(.*?)</dif\s*>', xml, re.S | re.I)
    if dif:
        files.append(('face_diff.bin', base64.b64decode(''.join(dif.group(1).split()))))
    else:
        log('WARNING: no <dif> in face.xml, face_diff.bin was not created')
    files.append(('face_high.fmdl', save_fmdl(face_meshes, bones, face_bones)))
    if hair_meshes:
        bones = load_templates()[0]
        for mesh in hair_meshes:  # re-bind to the fresh bone objects
            fresh = {b: bones[b.name] for b in mesh.boneGroup.bones}
            mesh.boneGroup.bones = [fresh[b] for b in mesh.boneGroup.bones]
            for v in mesh.vertices:
                v.boneMapping = {fresh[b]: w for b, w in v.boneMapping.items()}
        files.append(('hair_high.fmdl', save_fmdl(hair_meshes, bones, hair_bones)))
    write_fpk(os.path.join(out_dir, '#Win', 'face.fpk'), files)
    write(os.path.join(out_dir, '#Win', 'face.fpkd'), read(os.path.join(TEMPLATE, 'face.fpkd')))
    log('Done: %s' % out_dir)
    return out_dir


def convert_input(source, output_root, face_id='', log=print):
    """Accepts a face folder, an extracted CPK tree, or a .cpk file (any of them may hold several faces)."""
    face_id = str(face_id or '').strip()
    with tempfile.TemporaryDirectory() as work:
        faces = Cpk.resolve(source, work, log)
        if face_id and len(faces) > 1:
            log('Several faces found: ignoring the typed ID and using each face\'s own ID')
            face_id = ''
        results = []
        for found_id, folder in faces:
            new_id = face_id or found_id
            if not new_id:
                raise ValueError('Could not detect the player ID, type it in.')
            log('--- %s ---' % new_id)
            try:
                results.append(convert(folder, output_root, new_id, log))
            except Exception as error:
                if len(faces) == 1:
                    raise
                log('ERROR on %s: %s' % (new_id, error))
        return results


def preview_data(source_dir, log=print):
    """Light-weight geometry + colour textures of a PES 17 face, for the preview only."""
    loaded = find_models(source_dir, log)
    parser = ModelFile.ParserSettings()
    parser.strictParsing = False
    parser.ignoreParserWarnings = True
    models = []
    for entry in loaded.entries:
        if str(entry.entryType).lower() == 'eye' or os.path.basename(entry.modelPath).lower().startswith('oral'):
            continue
        models.append((entry, ModelFile.readModelFile(entry.modelPath, parser)[0]))
    names = {mesh.material for _, model in models for mesh in model.meshes}
    parts, cache = [], {}
    for entry, model in models:
        is_hair = is_hair_entry(entry, loaded.directory)
        resolver = Pes17Face.MaterialResolver(entry, names)
        for mesh in model.meshes:
            lower = mesh.material.lower()
            if 'occlusion' in lower:
                continue
            skin = 'eyelash' not in lower and (lower in ('face_phong', 'head_phong') or (not is_hair and 'hair' not in lower))
            path = resolver.textureSetFor(mesh.material).color
            if path not in cache:
                try:
                    cache[path] = unzlib(read(path)) if path and path.lower().endswith('.dds') else None
                except Exception:
                    cache[path] = None
            index = {id(v): i for i, v in enumerate(mesh.vertices)}
            parts.append({
                'positions': [(v.position.x, v.position.y, v.position.z) for v in mesh.vertices],
                'uvs': [(v.uv[0].u, v.uv[0].v) if v.uv else (0.0, 0.0) for v in mesh.vertices],
                'tris': [[index[id(v)] for v in f.vertices] for f in mesh.faces],
                'dds': cache[path], 'opaque': skin, 'key': path})
    if not parts:
        raise ValueError('No face meshes found.')
    return parts
