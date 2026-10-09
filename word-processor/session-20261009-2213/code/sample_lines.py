"""Print merged baselines around a probe string and key-position summary.
usage: python3 -I sample_lines.py PDF..."""
import re
import sys

import pymupdf

NS = lambda s: re.sub(r'\s+', '', s)


def baselines(page):
    L = []
    for b in page.get_text('rawdict')['blocks']:
        for ln in b.get('lines', []):
            chars = [c for s in ln['spans'] for c in s['chars']]
            t = ''.join(c['c'] for c in chars)
            if t.strip():
                ch = next(c for c in chars if c['c'].strip())
                L.append((round(ch['origin'][1], 2), round(ch['origin'][0], 2), t))
    ys = sorted({y for y, _, _ in L})
    merged, cur = [], None
    for y in ys:  # merge fragments within 0.5pt
        if cur and y - cur[0] <= 0.5:
            cur[1].extend(l for l in L if l[0] == y)
        else:
            cur = [y, [l for l in L if l[0] == y]]
            merged.append(cur)
    return [(y, min(l[1] for l in ls), ''.join(l[2] for l in sorted(ls, key=lambda l: l[1])))
            for y, ls in merged]


def summary(path):
    d = pymupdf.open(path)
    out = {'pages': d.page_count}
    for pi, p in enumerate(d):
        B = baselines(p)
        for i, (y, x, t) in enumerate(B):
            n = NS(t)
            if '상기부채비율계산시' in n and 'sample' not in out:
                seq = B[i:i + 5]
                out['sample'] = (pi + 1, [s[0] for s in seq], [s[1] for s in seq],
                                 [round(seq[k + 1][0] - seq[k][0], 2) for k in range(len(seq) - 1)])
            if n.startswith('연구개발기관명'):
                out['sig_x'] = (pi + 1, x, y, round(x * 25.4 / 72, 2))
            if n.startswith('산업통상부장관') or n.startswith('산업통상'):
                out['addressee'] = (pi + 1, x, y)
            if n.startswith('검토내용'):
                out.setdefault('tbl_header_pages', []).append(pi + 1)
            if n.startswith('년') and n.endswith('일') and len(n) <= 4:
                out['date'] = (pi + 1, x, y)
    out['chars'] = sum(len(NS(p.get_text())) for p in d)
    return out


if __name__ == '__main__':
    for f in sys.argv[1:]:
        print(f.split('/')[-1], summary(f))
