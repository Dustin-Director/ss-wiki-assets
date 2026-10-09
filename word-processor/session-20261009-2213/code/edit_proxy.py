"""LibreOffice proxy for edit tests on a COMBINED copy (NOT a Word test).
E1 lengthen a sentence, E2 sample paragraph 10->12pt, E3 duplicate a table row.
usage: python3 -I edit_proxy.py COMBINED.docx OUTDIR"""
import sys
import zipfile
from copy import deepcopy
from pathlib import Path

from lxml import etree as E

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def own(p):
    return ''.join(t.text or '' for t in p.iter(W + 't') if next(t.iterancestors(W + 'p')) is p)


def edit(src, out, fn):
    with zipfile.ZipFile(src) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    root = E.fromstring(parts['word/document.xml'])
    fn(root)
    parts['word/document.xml'] = E.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, b in parts.items():
            z.writestr(n, b)


def sample(root):
    return next(p for p in root.iter(W + 'p') if '상기 부채비율 계산시' in own(p))


def e1(root):
    t = list(sample(root).iter(W + 't'))[-1]
    t.text = (t.text or '') + ' [검증] 이 문장은 편집 재배치 확인을 위해 추가한 시험 문장입니다.' * 2


def e2(root):
    for sz in sample(root).iter(W + 'sz'):
        sz.set(W + 'val', '24')


def e3(root):
    tbl = list(root.iter(W + 'tbl'))[1]
    rows = tbl.findall(W + 'tr')
    row = next(r for r in rows if '기업의 부도' in ''.join(t.text or '' for t in r.iter(W + 't')))
    row.addnext(deepcopy(row))


if __name__ == '__main__':
    out = Path(sys.argv[2])
    for name, fn in [('E1_SENTENCE', e1), ('E2_SIZE12', e2), ('E3_TABLE_ROW', e3)]:
        edit(sys.argv[1], out / (name + '.docx'), fn)
