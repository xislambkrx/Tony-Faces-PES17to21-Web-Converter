"""Minimal CRI CPK reader (TOC, XOR-masked tables, CRILAYLA) and PES 17 face input resolver."""
import os, re, shutil, struct

FACE_PATH = re.compile(r'(?:^|[\\/])face[\\/]real[\\/](\d+)[\\/](.+)$', re.I)
INNER_CPK = re.compile(r'(?:^|[\\/])face[\\/]real[\\/](\d+)\.cpk$', re.I)  # face/real/<id>.cpk inside a CPK


def _unmask(data):
    out, m = bytearray(len(data)), 0x655f
    for i, b in enumerate(data):
        out[i] = b ^ (m & 0xFF)
        m = (m * 0x4115) & 0xFFFF
    return bytes(out)


def read_utf(data):
    """Parse an @UTF table into a list of row dicts."""
    if data[:4] != b'@UTF':
        data = _unmask(data)
    if data[:4] != b'@UTF':
        raise ValueError('Not a CPK table')
    body = data[8:]
    _, rows_off, str_off, data_off, _, ncols, row_w, nrows = struct.unpack('>HHIIIHHI', body[:24])

    def string(offset):
        start = str_off + offset
        return body[start:body.index(b'\0', start)].decode('utf-8', 'ignore')

    sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 8, 7: 8, 8: 4, 0xA: 4, 0xB: 8}
    fmts = {0: '>B', 1: '>b', 2: '>H', 3: '>h', 4: '>I', 5: '>i', 6: '>Q', 7: '>q', 8: '>f'}

    def value(kind, pos):
        if kind == 0xA:
            return string(struct.unpack_from('>I', body, pos)[0])
        if kind == 0xB:
            off, size = struct.unpack_from('>II', body, pos)
            return body[data_off + off:data_off + off + size]
        return struct.unpack_from(fmts[kind], body, pos)[0]

    pos, cols = 24, []
    for _ in range(ncols):
        flags = body[pos]
        name = string(struct.unpack_from('>I', body, pos + 1)[0])
        pos += 5
        kind, storage, const = flags & 0x0F, flags & 0xF0, None
        if storage == 0x30:
            const = value(kind, pos)
            pos += sizes[kind]
        cols.append((name, kind, storage, const))
    rows = []
    for r in range(nrows):
        p, row = rows_off + r * row_w, {}
        for name, kind, storage, const in cols:
            if storage == 0x50:
                row[name] = value(kind, p)
                p += sizes[kind]
            else:
                row[name] = const
        rows.append(row)
    return rows


def crilayla(data):
    """Decompress a CRILAYLA block."""
    size, head = struct.unpack_from('<II', data, 8)
    out = bytearray(size + 0x100)
    out[:0x100] = data[0x10 + head:0x10 + head + 0x100]
    pos, op = 0x10 + head - 1, size + 0x100 - 1
    pool = left = 0

    def bits(n):
        nonlocal pos, pool, left
        result = 0
        while n:
            if not left:
                pool, pos, left = data[pos], pos - 1, 8
            take = min(n, left)
            result = result << take | (pool >> (left - take)) & ((1 << take) - 1)
            left -= take
            n -= take
        return result

    while op >= 0x100:
        if bits(1):
            offset, length = bits(13) + 3, 3
            for width in (2, 3, 5):
                part = bits(width)
                length += part
                if part != (1 << width) - 1:
                    break
            else:
                while True:
                    part = bits(8)
                    length += part
                    if part != 255:
                        break
            for _ in range(length):
                out[op] = out[op + offset]
                op -= 1
        else:
            out[op] = bits(8)
            op -= 1
    return bytes(out)


def list_entries(path):
    """[(dir, name, offset, stored_size, extract_size)] from a CPK file."""
    with open(path, 'rb') as f:
        head = f.read(16)
        if head[:4] != b'CPK ':
            raise ValueError('%s is not a CPK file' % os.path.basename(path))
        header = read_utf(f.read(struct.unpack_from('<I', head, 8)[0]))[0]
        toc_at, content_at = header.get('TocOffset'), header.get('ContentOffset')
        if not toc_at:
            raise ValueError('CPK has no TOC')
        f.seek(toc_at)
        toc_head = f.read(16)
        rows = read_utf(f.read(struct.unpack_from('<I', toc_head, 8)[0]))
    base = toc_at
    if content_at and content_at < toc_at:
        base = content_at
    return [((r.get('DirName') or ''), r['FileName'], base + r['FileOffset'], r['FileSize'],
             r.get('ExtractSize') or r['FileSize']) for r in rows]


def extract_faces(cpk_path, out_root, log=print, depth=0):
    """Extract face/real/<id>/* from a CPK into out_root/<id>/*. Returns the ids.
    A CPK inside it (face/real/<id>.cpk) is opened too."""
    ids = {}
    with open(cpk_path, 'rb') as f:
        for folder, name, offset, size, full in list_entries(cpk_path):
            full_path = (folder + '/' + name).replace('\\', '/')
            match = FACE_PATH.search(full_path)
            inner = INNER_CPK.search(full_path)
            if not match and not inner:
                continue
            f.seek(offset)
            data = f.read(size)
            if data[:8] == b'CRILAYLA':
                data = crilayla(data)
            if inner and depth < 3:
                nested = os.path.join(out_root, '_inner', inner.group(1) + '.cpk')
                os.makedirs(os.path.dirname(nested), exist_ok=True)
                with open(nested, 'wb') as out:
                    out.write(data)
                for face_id in extract_faces(nested, out_root, log, depth + 1):
                    ids[face_id] = True
                os.remove(nested)
                continue
            if not match:
                continue
            target = os.path.join(out_root, match.group(1), *re.split(r'[\\/]', match.group(2)))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, 'wb') as out:
                out.write(data)
            ids[match.group(1)] = True
    log('%s: found %d face(s)' % (os.path.basename(cpk_path), len(ids)))
    return list(ids)


def _has_face_files(folder):
    for _, _, files in os.walk(folder):
        if any(n.lower() == 'face.xml' or n.lower().endswith('.model') for n in files):
            return True
    return False


def resolve(path, work_dir, log=print):
    """Turn a dropped/picked path into [(face_id or None, face_folder)].

    Accepts: a PES 17 face folder, an extracted 'common' tree (or any folder above
    face/real/<id>), a folder holding .cpk files, or a single .cpk file."""
    path = os.path.abspath(path.strip().strip('"'))
    if os.path.isfile(path):
        if not path.lower().endswith('.cpk'):
            raise ValueError('Drop a folder or a .cpk file.')
        cpks = [path]
        root = path
    elif os.path.isdir(path):
        names = os.listdir(path)
        if any(n.lower() == 'face.xml' or n.lower().endswith('.model') for n in names):
            digits = re.findall(r'\d+', os.path.basename(path))
            return [(digits[0] if digits else None, path)]
        found = []  # extracted tree: .../face/real/<id>/
        for dirpath, dirnames, _ in os.walk(path):
            if re.search(r'[\\/]face[\\/]real$', dirpath, re.I):
                found += [(d, os.path.join(dirpath, d)) for d in sorted(dirnames) if d.isdigit()]
                dirnames[:] = []
        if not found:  # numeric folders holding face files, e.g. the 'real' folder itself
            for dirpath, dirnames, _ in os.walk(path):
                for d in sorted(dirnames):
                    if d.isdigit() and _has_face_files(os.path.join(dirpath, d)):
                        found.append((d, os.path.join(dirpath, d)))
                dirnames[:] = [d for d in dirnames if not d.isdigit()]
        cpks = [os.path.join(p, n) for p, _, ns in os.walk(path) for n in sorted(ns) if n.lower().endswith('.cpk')]
        if found and not cpks:
            return found
        if not found and not cpks:
            return [(None, path)]  # let the converter report what is missing
        root = path
    else:
        raise ValueError('Path not found: %s' % path)

    result = list(found) if os.path.isdir(path) else []
    for cpk in cpks:
        log('Reading %s ...' % os.path.basename(cpk))
        target = os.path.join(work_dir, str(len(result)) + '_' + os.path.basename(cpk))
        for face_id in extract_faces(cpk, target, log):
            if face_id not in [r[0] for r in result]:
                result.append((face_id, os.path.join(target, face_id)))
    if not result:
        raise ValueError('No face/real/<id> files found in %s' % os.path.basename(root))
    return result
