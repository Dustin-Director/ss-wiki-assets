"""Trace controls (tables/objects) of paragraphs whose stored line height exceeds
the nominal percent pitch. Reads CTRL_HEADER (ctrl id, object attr bit0 =
treat-as-char, object height HWPUNIT).
usage: python3 -I ctrl_trace.py FILE.hwp RAW.json"""
import json
import struct
import sys

import olefile

sys.path.insert(0, __file__.rsplit('/', 1)[0])
from hwp_raw import PARA_HEADER, TAG_BEGIN, records, stream  # noqa: E402

CTRL_HEADER = TAG_BEGIN + 55


def controls(path):
    ole = olefile.OleFileIO(path)
    comp = bool(struct.unpack_from('<I', ole.openstream('FileHeader').read(), 36)[0] & 1)
    out, idx, stack = {}, -1, []
    secs = sorted('/'.join(e) for e in ole.listdir() if e[0] == 'BodyText')
    for sec in secs:
        for tag, level, _, b in records(stream(ole, sec, comp)):
            if tag == PARA_HEADER:
                idx += 1
                while stack and stack[-1][1] >= level:
                    stack.pop()
                stack.append((idx, level))
            elif tag == CTRL_HEADER and stack and level == stack[-1][1] + 1:
                cid = b[:4][::-1].decode('latin1')
                info = {'ctrl': cid}
                if cid in ('tbl ', 'gso ') and len(b) >= 24:
                    attr, voff, hoff, w, h = struct.unpack_from('<Iiiii', b, 4)
                    info.update(treat_as_char=attr & 1, width=w, height=h, vert_rel=(attr >> 3) & 3)
                out.setdefault(stack[-1][0], []).append(info)
    return out


if __name__ == '__main__':
    d = json.load(open(sys.argv[2]))
    PS, CS = d['PARA_SHAPE'], d['CHAR_SHAPE']
    ctl = controls(sys.argv[1])
    rows = []
    for p in d['paragraphs']:
        sizes = {(CS[c]['base_size'], CS[c]['rel_size'][0]) for _, c in p['char_shapes']}
        if len(sizes) != 1 or not p['lines']:
            continue
        b, r = next(iter(sizes))
        pitch = b * r / 100 * PS[p['para_shape']]['line_spacing'] / 100
        for li, l in enumerate(p['lines']):
            if l['line_height'] + l['line_spacing'] - pitch > 1000:
                objs = [c for c in ctl.get(p['index'], []) if c['ctrl'] in ('tbl ', 'gso ')]
                rows.append({'para': p['index'], 'line': li, 'line_height': l['line_height'],
                             'nominal': b * r / 100, 'objects': objs,
                             'inline_obj_height': max([o['height'] for o in objs
                                                       if o.get('treat_as_char')], default=None),
                             'text': p['text'][:16]})
    print(json.dumps(rows, ensure_ascii=False))
