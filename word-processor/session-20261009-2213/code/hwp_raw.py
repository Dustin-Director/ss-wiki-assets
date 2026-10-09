"""Independent HWP5 raw reader (no hwplib, no POI).

OLE container via `olefile`; DocInfo/BodyText records decoded by hand from
the HWP 5.0 rev1.3 spec (record header, PARA_SHAPE, CHAR_SHAPE,
PARA_HEADER, PARA_TEXT, PARA_CHAR_SHAPE, PARA_LINE_SEG).
Values are returned raw; unit interpretation is left to the caller.

usage: python3 -I hwp_raw.py FILE.hwp OUT.json
"""
import json
import struct
import sys
import zlib

import olefile

TAG_BEGIN = 0x10
DOCINFO = {TAG_BEGIN + 5: 'CHAR_SHAPE', TAG_BEGIN + 9: 'PARA_SHAPE'}
PARA_HEADER, PARA_TEXT, PARA_CHAR_SHAPE, PARA_LINE_SEG = (TAG_BEGIN + 50, TAG_BEGIN + 51,
                                                          TAG_BEGIN + 52, TAG_BEGIN + 53)
CTRL_TABLE = TAG_BEGIN + 61  # HWPTAG_TABLE
# PARA_TEXT control characters occupying 8 WCHARs (inline + extended)
WIDE_CTRL = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}


def records(buf):
    off = 0
    while off + 4 <= len(buf):
        hdr, = struct.unpack_from('<I', buf, off)
        tag, level, size = hdr & 0x3FF, (hdr >> 10) & 0x3FF, hdr >> 20
        start = off + 4
        if size == 0xFFF:
            size, = struct.unpack_from('<I', buf, start)
            start += 4
        yield tag, level, start, buf[start:start + size]
        off = start + size


def stream(ole, name, compressed):
    data = ole.openstream(name).read()
    return zlib.decompress(data, -15) if compressed else data


def para_shape(b):
    v = {}
    (v['attr1'], v['left'], v['right'], v['indent'], v['prev'], v['next'],
     v['line_spacing_old']) = struct.unpack_from('<Iiiiiii', b, 0)
    v['tab_def'], v['numbering'], v['border_fill'] = struct.unpack_from('<HHH', b, 28)
    if len(b) >= 46:
        v['attr2'], = struct.unpack_from('<I', b, 42)
    if len(b) >= 54:
        v['attr3'], v['line_spacing'] = struct.unpack_from('<II', b, 46)
    v['line_type_old'] = v['attr1'] & 0x3
    if 'attr3' in v:
        v['line_type'] = v['attr3'] & 0x1F
    v['use_grid'] = (v['attr1'] >> 8) & 1
    v['bytes'] = len(b)
    return v


def char_shape(b):
    faces = struct.unpack_from('<7H', b, 0)
    ratio = struct.unpack_from('<7B', b, 14)
    spacing = struct.unpack_from('<7b', b, 21)
    rel = struct.unpack_from('<7B', b, 28)
    offset = struct.unpack_from('<7b', b, 35)
    base, attr = struct.unpack_from('<iI', b, 42)
    return {'faces': faces, 'ratio': ratio, 'spacing': spacing, 'rel_size': rel,
            'offset': offset, 'base_size': base, 'attr': attr,
            'bold': (attr >> 1) & 1, 'italic': attr & 1}


def para_text(b):
    u = struct.unpack_from('<%dH' % (len(b) // 2), b)
    out, i = [], 0
    while i < len(u):
        c = u[i]
        if c in WIDE_CTRL:
            out.append('￼' if c == 11 else '')  # 11 = table/object anchor
            i += 8
            continue
        if c < 32:
            out.append('\n' if c in (10, 13) else '')
        else:
            out.append(chr(c))
        i += 1
    return ''.join(out)


def line_segs(b):
    segs = []
    for o in range(0, len(b) - 35, 36):
        t = struct.unpack_from('<iiiiiiiiI', b, o)
        segs.append(dict(zip(['text_start', 'vertpos', 'line_height', 'text_height',
                              'baseline_gap', 'line_spacing', 'horzpos', 'seg_width',
                              'tag'], t)))
    return segs


def read(path):
    ole = olefile.OleFileIO(path)
    fh = ole.openstream('FileHeader').read()
    ver = struct.unpack_from('<I', fh, 32)[0]
    props, = struct.unpack_from('<I', fh, 36)
    compressed = bool(props & 1)
    di = stream(ole, 'DocInfo', compressed)
    shapes = {'PARA_SHAPE': [], 'CHAR_SHAPE': []}
    for tag, level, start, b in records(di):
        kind = DOCINFO.get(tag)
        if kind == 'PARA_SHAPE':
            v = para_shape(b)
            v['id'] = len(shapes[kind])
            v['docinfo_offset'] = start
            shapes[kind].append(v)
        elif kind == 'CHAR_SHAPE':
            v = char_shape(b)
            v['id'] = len(shapes[kind])
            shapes[kind].append(v)
    paras = []
    sections = sorted(n for n in ('/'.join(e) for e in ole.listdir()) if n.startswith('BodyText/'))
    for sec in sections:
        body = stream(ole, sec, compressed)
        cur = None
        for tag, level, start, b in records(body):
            if tag == PARA_HEADER:
                nchars, mask, shape_id, style_id = struct.unpack_from('<IIHB', b, 0)
                cur = {'section': sec, 'index': len(paras), 'level': level,
                       'para_shape': shape_id, 'style': style_id,
                       'nchars': nchars & 0x7FFFFFFF, 'text': '', 'char_shapes': [],
                       'lines': []}
                paras.append(cur)
            elif cur is None:
                continue
            elif tag == PARA_TEXT and level == cur['level'] + 1:
                cur['text'] = para_text(b)
            elif tag == PARA_CHAR_SHAPE and level == cur['level'] + 1:
                cur['char_shapes'] = [list(struct.unpack_from('<II', b, o))
                                      for o in range(0, len(b) - 7, 8)]
            elif tag == PARA_LINE_SEG and level == cur['level'] + 1:
                cur['lines'] = line_segs(b)
    return {'file': path, 'version_raw': ver, 'compressed': compressed,
            'docinfo_bytes': len(di), **shapes, 'paragraphs': paras}


if __name__ == '__main__':
    res = read(sys.argv[1])
    with open(sys.argv[2], 'w') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(sys.argv[1], 'para_shapes', len(res['PARA_SHAPE']), 'char_shapes',
          len(res['CHAR_SHAPE']), 'paragraphs', len(res['paragraphs']))
