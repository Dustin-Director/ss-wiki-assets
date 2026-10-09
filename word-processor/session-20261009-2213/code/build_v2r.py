"""D10-only controlled DOCX post-processing (V2R = V2 rebuilt in this session).

Not a general converter. The original build_v2.py / V2 DOCX were not available,
so V2R re-implements the rules documented in the handoff from:
  - V1 D10_PAGE.docx / D10_TABLE.docx / D10_FONT_ONLY.docx (hash-verified)
  - an independent raw read of D10.hwp (hwp_raw.py JSON)

Variants
  V2R_LINE       PAGE + exact line pitch for single-size percent paragraphs
  V2R_INDENT     PAGE + positive body-level left margin  raw/10 twips
  V2R_COMBINED   PAGE + LINE + INDENT + V1 TABLE settings (copied verbatim)
  X1_PAGE_MARGIN FONT_ONLY + page size/margins only          (PAGE split)
  X2_PAGE_HDRREF FONT_ONLY + blank header reference removed  (PAGE split)
  X3_COMB_HANG   V2R_COMBINED + negative first-line indent (hanging) raw/10 twips

usage: python3 -I build_v2r.py RAW_D10.json FONT_ONLY.docx PAGE.docx TABLE.docx OUTDIR
"""
import hashlib
import json
import re
import sys
import zipfile
from copy import deepcopy
from pathlib import Path

from lxml import etree as E

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
q = lambda s: '{%s}%s' % (W, s)
ns = lambda s: re.sub(r'\s+', '', s)
PPR_ORDER = ('pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr '
             'suppressLineNumbers pBdr shd tabs suppressAutoHyphens kinsoku wordWrap '
             'overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi adjustRightInd '
             'snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc '
             'textDirection textAlignment textboxTightWrap outlineLvl divId cnfStyle rPr '
             'sectPr pPrChange').split()


def load(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def own(p):
    return ''.join(t.text or '' for t in p.iter(q('t'))
                   if next(p2 for p2 in t.iterancestors(q('p'))) is p)


def nonempty(root):
    return [p for p in root.iter(q('p')) if ns(own(p))]


def ppr(p):
    pr = p.find(q('pPr'))
    if pr is None:
        pr = E.Element(q('pPr'))
        p.insert(0, pr)
    return pr


def child(pr, name):
    el = pr.find(q(name))
    if el is None:
        el = E.SubElement(pr, q(name))
        pr[:] = sorted(pr, key=lambda e: PPR_ORDER.index(E.QName(e).localname)
                       if E.QName(e).localname in PPR_ORDER else len(PPR_ORDER))
    return el


def half_even(x):
    return int(round(x))  # Python round = ties-to-even


class Source:
    def __init__(self, raw):
        self.ps, self.cs = raw['PARA_SHAPE'], raw['CHAR_SHAPE']
        self.paras = [p for p in raw['paragraphs'] if ns(p['text'].replace('￼', ''))]

    def map_to(self, root):
        dp = nonempty(root)
        if len(dp) != len(self.paras):
            raise SystemExit('STOP: paragraph count mismatch %d vs %d' % (len(dp), len(self.paras)))
        for a, b in zip(self.paras, dp):
            if ns(a['text'].replace('￼', '')) != ns(own(b)):
                raise SystemExit('STOP: paragraph text mismatch at raw %d' % a['index'])
        return list(zip(self.paras, dp))


def line_rule(src, sp):
    """Return (twips, evidence) or (None, reason)."""
    shape = src.ps[sp['para_shape']]
    if shape.get('line_type', shape['line_type_old']) != 0:
        return None, 'line type not percent'
    sizes = {(src.cs[c]['base_size'], src.cs[c]['rel_size'][0]) for _, c in sp['char_shapes']}
    if len(sizes) != 1:
        return None, 'mixed sizes %s' % sorted(sizes)
    base, rel = sizes.pop()
    nominal = base * rel / 100.0                # HWPUNIT (1/100 pt)
    pitch = nominal * shape['line_spacing'] / 100.0
    stored = {l['line_height'] + l['line_spacing'] for l in sp['lines']}
    if stored != {half_even(pitch)}:
        return None, 'stored pitch %s != computed %.2f' % (sorted(stored), pitch)
    return half_even(pitch / 5.0), {'nominal_hu': nominal, 'percent': shape['line_spacing'],
                                     'pitch_hu': pitch, 'stored_pitch_hu': sorted(stored)}


def apply_line(root, src, log):
    for sp, dp in src.map_to(root):
        tw, ev = line_rule(src, sp)
        if tw is None:
            log.append({'raw_para': sp['index'], 'line': 'SKIPPED', 'reason': ev})
            continue
        s = child(ppr(dp), 'spacing')
        s.set(q('line'), str(tw))
        s.set(q('lineRule'), 'exact')
        log.append({'raw_para': sp['index'], 'line_twips': tw, 'lineRule': 'exact', **ev})


def apply_indent(root, src, log):
    for sp, dp in src.map_to(root):
        shape = src.ps[sp['para_shape']]
        if sp['level'] != 0 or shape['left'] <= 0:
            continue
        ind = child(ppr(dp), 'ind')
        old = ind.get(q('start'))
        ind.set(q('start'), str(half_even(shape['left'] / 10.0)))
        log.append({'raw_para': sp['index'], 'left_raw': shape['left'], 'start_old': old,
                    'start_new': ind.get(q('start')), 'rule': 'raw/10 twips (=raw/200 pt)',
                    'evidence': 'LINE_SEG horzpos=%d' % sp['lines'][0]['horzpos']})


def apply_hanging(root, src, log):
    for sp, dp in src.map_to(root):
        shape = src.ps[sp['para_shape']]
        if shape['indent'] >= 0 or shape['left'] < 0:
            continue
        pr = ppr(dp)
        if pr.find(q('ind')) is not None:
            log.append({'raw_para': sp['index'], 'hanging': 'SKIPPED', 'reason': 'existing ind'})
            continue
        hang = half_even(-shape['indent'] / 10.0)
        ind = child(pr, 'ind')
        ind.set(q('start'), str(half_even(shape['left'] / 10.0) + hang))
        ind.set(q('hanging'), str(hang))
        log.append({'raw_para': sp['index'], 'indent_raw': shape['indent'], 'left_raw': shape['left'],
                    'start': ind.get(q('start')), 'hanging': hang})


def copy_table(root, table_root, log):
    td, tt = list(root.iter(q('tbl'))), list(table_root.iter(q('tbl')))
    assert len(td) == len(tt) == 2
    for ti, (d, t) in enumerate(zip(td, tt)):
        dpr, tpr = d.find(q('tblPr')), t.find(q('tblPr'))
        for el in dpr.findall(q('tblCellMar')):
            dpr.remove(el)
        dpr.append(deepcopy(tpr.find(q('tblCellMar'))))
        dcs, tcs = list(d.iter(q('tc'))), list(t.iter(q('tc')))
        assert len(dcs) == len(tcs)
        for a, b in zip(dcs, tcs):
            pa = a.find(q('tcPr'))
            for el in pa.findall(q('tcMar')):
                pa.remove(el)
            pa.append(deepcopy(b.find(q('tcPr')).find(q('tcMar'))))
        for ri, (ra, rb) in enumerate(zip(d.findall(q('tr')), t.findall(q('tr')))):
            hb = rb.find(q('trPr')).find(q('tblHeader'))
            if hb is not None:
                pr = ra.find(q('trPr'))
                if pr is None:
                    pr = E.Element(q('trPr'))
                    ra.insert(0, pr)
                pr.append(deepcopy(hb))
                log.append({'table': ti, 'repeat_header_row': ri})
    sort_known(root)


def sort_known(root):
    orders = {'tcPr': 'cnfStyle tcW gridSpan hMerge vMerge tcBorders shd noWrap tcMar textDirection '
                      'tcFitText vAlign hideMark'.split(),
              'trPr': 'cnfStyle divId gridBefore gridAfter wBefore wAfter cantSplit trHeight '
                      'tblHeader tblCellSpacing jc hidden'.split(),
              'tblPr': 'tblStyle tblpPr tblOverlap bidiVisual tblStyleRowBandSize tblStyleColBandSize '
                       'tblW jc tblCellSpacing tblInd tblBorders shd tblLayout tblCellMar tblLook '
                       'tblCaption tblDescription'.split()}
    for kind, order in orders.items():
        for el in root.iter(q(kind)):
            el[:] = sorted(el, key=lambda e: order.index(E.QName(e).localname)
                           if E.QName(e).localname in order else len(order))


def copy_page(root, page_root, log):
    sd, sp = root.find('.//' + q('sectPr')), page_root.find('.//' + q('sectPr'))
    for name in ('pgSz', 'pgMar'):
        old = sd.find(q(name))
        old.getparent().replace(old, deepcopy(sp.find(q(name))))
    log.append({'page': 'pgSz/pgMar copied from V1 PAGE (HWPUNIT/5 twips)'})


def drop_header_ref(root, log):
    sd = root.find('.//' + q('sectPr'))
    for ref in sd.findall(q('headerReference')):
        sd.remove(ref)
        log.append({'removed_headerReference': ref.get('{%s}id' % R), 'part_retained': True})


def strip(root, targets):
    r = deepcopy(root)
    for el in list(r.iter()):
        if not isinstance(el.tag, str):
            continue
        name = E.QName(el).localname
        if 'line' in targets and name == 'spacing':
            for a in ('line', 'lineRule'):
                el.attrib.pop(q(a), None)
            if not el.attrib:
                el.getparent().remove(el)
        if 'ind' in targets and name == 'ind' and E.QName(el.getparent()).localname == 'pPr':
            el.getparent().remove(el)
        if 'table' in targets and name in ('tblCellMar', 'tcMar', 'tblHeader'):
            el.getparent().remove(el)
        if 'page' in targets and name in ('pgSz', 'pgMar', 'headerReference'):
            el.getparent().remove(el)
    sort_known(r)
    return E.tostring(r, method='c14n')


def write(parts, root, out):
    data = E.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, b in parts.items():
            zi = zipfile.ZipInfo(n, date_time=(2026, 10, 9, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data if n == 'word/document.xml' else b)
    with zipfile.ZipFile(out) as z:
        assert set(z.namelist()) == set(parts)
        assert all(z.read(n) == b for n, b in parts.items() if n != 'word/document.xml')
    return hashlib.sha256(Path(out).read_bytes()).hexdigest()


def main(raw_json, font_only, page, table, outdir):
    src = Source(json.load(open(raw_json)))
    P = {k: load(v) for k, v in dict(font=font_only, page=page, table=table).items()}
    doc = {k: E.fromstring(v['word/document.xml']) for k, v in P.items()}
    runs = lambda r: [E.tostring(e, method='c14n') for e in r.iter(q('r'))]
    out, report = Path(outdir), {}
    out.mkdir(parents=True, exist_ok=False)
    plan = [
        ('V2R_LINE', 'page', [('line', apply_line)], {'line'}),
        ('V2R_INDENT', 'page', [('ind', apply_indent)], {'ind'}),
        ('V2R_COMBINED', 'page', [('line', apply_line), ('ind', apply_indent),
                                  ('table', lambda r, s, l: copy_table(r, doc['table'], l))],
         {'line', 'ind', 'table'}),
        ('X1_PAGE_MARGIN', 'font', [('page', lambda r, s, l: copy_page(r, doc['page'], l))], {'page'}),
        ('X2_PAGE_HDRREF', 'font', [('page', lambda r, s, l: drop_header_ref(r, l))], {'page'}),
        ('X3_COMB_HANG', 'page', [('line', apply_line), ('ind', apply_indent),
                                  ('table', lambda r, s, l: copy_table(r, doc['table'], l)),
                                  ('hang', apply_hanging)], {'line', 'ind', 'table'}),
    ]
    for name, base, steps, targets in plan:
        root, log = deepcopy(doc[base]), []
        for _, fn in steps:
            fn(root, src, log)
        assert runs(root) == runs(doc[base]), name + ': runs changed'
        assert strip(root, targets) == strip(doc[base], targets), name + ': untargeted XML changed'
        sha = write(P[base], root, out / (name + '.docx'))
        report[name] = {'base': base, 'targets': sorted(targets), 'sha256': sha, 'changes': log,
                        'counts': {'line_exact': sum('line_twips' in c for c in log),
                                   'line_skipped': sum(c.get('line') == 'SKIPPED' for c in log),
                                   'indent_fixed': sum('start_new' in c for c in log),
                                   'hanging_set': sum('hanging' in c and c.get('hanging') != 'SKIPPED'
                                                      for c in log)}}
        print(name, report[name]['counts'], sha[:16])
    (out / 'changes-v2r.json').write_text(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main(*sys.argv[1:6])
