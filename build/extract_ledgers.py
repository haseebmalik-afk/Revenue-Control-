"""Build inputs/invoices_2026.json from the accounting ledgers (source of truth) instead of the receivables sheet.

Inputs (build/ledgers/):
  qbo_2026.json    invoices dated 2026 from the three QuickBooks companies (ITCAN UAE, Al Taathir UAE, Moontech),
                   one record per invoice with its sales lines, TotalTax and GlobalTaxCalculation
  qbo_extra.json   credit memos dated 2026 (refunds / cancellations)
  taxcodes.json    tax code id -> name per company
  zoho_2026.json   ITCAN KSA (Zoho Books, SAR) invoices with line items

Output: one record PER INVOICE LINE (the engine matches each line on its own service month and brand):
  inv, line, tab, entity, client (ledger customer), brand (parsed from the line), desc (line text), date,
  gross (line incl. VAT), net_aed (line excl. VAT, AED), vat (code name), status, cancelled, refund_aed, kind

Rules: VAT comes from the ledger (line amount is always VAT-exclusive in QBO; Zoho sub_total is exclusive).
       SAR -> AED at 0.98. Intercompany invoices (Moontech Ltd / ITCAN FZ LLE) are excluded.
       KSA non-performance income (Google Workspace resale, hackathon) is kept with kind='other' and excluded from variances.
"""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
LED = os.path.join(HERE, 'ledgers')
SAR_TO_AED = 0.98
INTERCO = {'Moontech Ltd', 'ITCAN FZ LLE'}
NONPERF_KSA = {'Sahseh Digital Marketing LLC', 'Manassah Trading LTD', "Sa'ed Establishment to Provide Meals"}

qbo = json.load(open(os.path.join(LED, 'qbo_2026.json')))
extra = json.load(open(os.path.join(LED, 'qbo_extra.json')))
tc = json.load(open(os.path.join(LED, 'taxcodes.json')))
zoho = json.load(open(os.path.join(LED, 'zoho_2026.json')))

def seg(desc):
    return [s.strip() for s in (desc or '').replace('\r', '').split('\n') if s.strip()]

def brand_of(cust, desc):
    s = seg(desc)
    if cust.startswith('Alshaya'):
        return s[0] if s else ''
    if cust == 'Al Yasra':
        m = re.search(r'ROAS Campaign\s*-\s*([A-Za-z ]+?)\s*(/|$)', (desc or '').replace('\n', ' / '))
        if m: return m.group(1).strip() + ' (ROAS)'
        return s[-1] if s else ''
    if cust == 'Nayomi':
        for x in s:
            if x in ('Nayomi', 'Dreams'): return x
    if cust == 'KOJ':
        m = re.search(r'The Body Shop (UAE|KSA)', desc or '')
        return 'The Body Shop ' + m.group(1) if m else 'The Body Shop'
    return ''

out = []
for inv in qbo + [e for e in extra if e['kind'] == 'creditmemo']:
    if inv['cust'] in INTERCO: continue
    kind = inv.get('kind', 'invoice')
    sign = -1 if kind == 'creditmemo' else 1
    total, tax = inv['total'] or 0.0, inv['tax'] or 0.0
    net_total = total - tax
    for n, ln in enumerate(inv['lines']):
        amt = ln['amt'] or 0.0
        share = amt / net_total if net_total else 0
        codes = tc.get(inv['co'], {})
        out.append(dict(tab='QBO ' + inv['co'], entity=inv['co'], inv=inv['num'], line=n + 1, client=inv['cust'], brand=brand_of(inv['cust'], ln['desc']),
                        desc=(ln['desc'] or '').replace('\n', ' / '), item=ln.get('item'), date=inv['date'],
                        gross=round(sign * (amt + tax * share), 2), currency='AED', vat=codes.get(str(ln.get('tax')), str(ln.get('tax'))),
                        net_aed=round(sign * amt, 2), status='Open' if (inv.get('bal') or 0) > 0 else 'Paid', amend='', cancelled=False,
                        refund_aed=0.0, refund_date=None, kind=kind, qbo_id=inv['id']))
for inv in zoho:
    kind = 'other' if inv['cust'] in NONPERF_KSA else 'invoice'
    for n, ln in enumerate(inv['lines']):
        amt = ln['amt'] or 0.0
        out.append(dict(tab='Zoho KSA', entity='ITCAN KSA', inv=str(inv['num']), line=n + 1, client=inv['cust'], brand='', desc=(ln['desc'] or '').replace('\n', ' / '),
                        item=ln.get('name'), date=inv['date'], gross=round(amt * (1 + (ln.get('taxp') or 0) / 100), 2), currency='SAR',
                        vat=f"KSA VAT {ln.get('taxp')}%", net_aed=round(amt * SAR_TO_AED, 2), status='Paid' if inv['status'] == 'paid' else 'Open',
                        amend='', cancelled=inv['status'] == 'void', refund_aed=0.0, refund_date=None, kind=kind))
json.dump(out, open(os.path.join(HERE, 'inputs', 'invoices_2026.json'), 'w'), indent=1, ensure_ascii=False)
print(len(out), 'ledger lines ->', 'inputs/invoices_2026.json', '| net AED', round(sum(o['net_aed'] for o in out if o['kind'] != 'other')))
