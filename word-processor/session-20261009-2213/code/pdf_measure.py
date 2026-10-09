"""Measure PDFs: page count, metadata, embedded fonts, and line/span origins
for named probe strings. Coordinates: pt from page top-left (PyMuPDF), 72pt/inch.

usage: python3 -I pdf_measure.py OUT.json PDF [PDF ...]
Probe matching ignores whitespace; a probe hit records every line whose
whitespace-stripped text contains the probe prefix.
"""
import json
import re
import sys

import pymupdf

PROBES = {
    'sample_debt_ratio': '상기부채비율계산시',
    'sig_org': '연구개발기관명',
    'sig_head': '연구개발기관의장',
    'sig_pi': '연구책임자:',
    'date_line': '년월일',
    'addressee': '산업통상부장관',
    'tbl_header': '검토내용',
    'title': '신청자격적정성확인서',
    'kifrs': '한국채택국제회계기준',
}
NS = lambda s: re.sub(r'\s+', '', s)


def lines(page):
    out = []
    for b in page.get_text('rawdict')['blocks']:
        for ln in b.get('lines', []):
            spans = ln['spans']
            text = ''.join(c['c'] for s in spans for c in s['chars'])
            if not text.strip():
                continue
            first = next(c for s in spans for c in s['chars'] if c['c'].strip())
            out.append({'text': text, 'x': round(first['origin'][0], 3),
                        'y': round(first['origin'][1], 3),
                        'fonts': sorted({s['font'] for s in spans}),
                        'sizes': sorted({round(s['size'], 2) for s in spans})})
    return out


def measure(path):
    doc = pymupdf.open(path)
    res = {'file': path, 'pages': doc.page_count, 'metadata': doc.metadata,
           'page_size_pt': [round(doc[0].rect.width, 2), round(doc[0].rect.height, 2)],
           'fonts': sorted({f[3] for p in doc for f in p.get_fonts()}),
           'chars_nows': 0, 'probes': {k: [] for k in PROBES}, 'per_page_lines': []}
    for pi, page in enumerate(doc):
        ls = lines(page)
        res['per_page_lines'].append(len(ls))
        res['chars_nows'] += len(NS(page.get_text()))
        for ln in ls:
            t = NS(ln['text'])
            for k, pr in PROBES.items():
                if pr in t:
                    res['probes'][k].append({'page': pi + 1, **ln, 'text': ln['text'][:40]})
    return res


if __name__ == '__main__':
    out = [measure(p) for p in sys.argv[2:]]
    json.dump(out, open(sys.argv[1], 'w'), ensure_ascii=False, indent=1)
