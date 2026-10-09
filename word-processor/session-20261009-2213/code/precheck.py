"""Numeric prechecks from raw HWP JSON (no output rendering).
1) line pitch: single-size percent paragraphs, computed size*rel*pct vs stored
   line_height+line_spacing per line (strict = |diff| <= 1 HWPUNIT = 0.01pt)
2) left margin: paragraphs with left != 0 -> stored horzpos vs left/2
usage: python3 -I precheck.py RAW.json..."""
import json
import re
import sys
from collections import Counter

ns = lambda s: re.sub(r'\s+', '', s)


def check(path):
    d = json.load(open(path))
    PS, CS = d['PARA_SHAPE'], d['CHAR_SHAPE']
    res = Counter()
    worst, examples, left = 0, [], Counter()
    for p in d['paragraphs']:
        if not ns(p['text'].replace('￼', '')) or not p['lines']:
            continue
        sh = PS[p['para_shape']]
        res['nonempty'] += 1
        if sh.get('line_type', sh['line_type_old']) != 0:
            res['non_percent'] += 1
            continue
        sizes = {(CS[c]['base_size'], CS[c]['rel_size'][0]) for _, c in p['char_shapes']}
        if len(sizes) != 1:
            res['mixed'] += 1
            continue
        b, r = next(iter(sizes))
        pitch = b * r / 100 * sh['line_spacing'] / 100
        diffs = [l['line_height'] + l['line_spacing'] - pitch for l in p['lines']]
        m = max(abs(x) for x in diffs)
        res['single'] += 1
        res['strict' if m <= 1 else 'off'] += 1
        if m > worst:
            worst = m
        if m > 1 and len(examples) < 6:
            examples.append({'para': p['index'], 'size': b, 'pct': sh['line_spacing'],
                             'computed_hu': pitch, 'stored': [(l['line_height'], l['line_spacing'])
                                                              for l in p['lines'][:3]],
                             'has_object_anchor': '￼' in p['text'], 'text': p['text'][:20]})
        if sh['left']:
            hp = {l['horzpos'] for l in p['lines']}
            left['half' if hp == {sh['left'] // 2} or hp == {round(sh['left'] / 2)} else
                 'equal' if hp == {sh['left']} else 'other'] += 1
    return {'file': path.split('/')[-1], **res, 'worst_hu': round(worst, 2),
            'left_vs_horzpos': dict(left), 'examples': examples}


if __name__ == '__main__':
    out = [check(p) for p in sys.argv[1:]]
    print(json.dumps(out, ensure_ascii=False, indent=1))
