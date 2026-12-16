"""Extract the 2026-relevant invoices from the Receivables Status Sheet export.

Usage:  python3 extract_receivables.py <receivables.xlsx>  ->  writes inputs/invoices_2026.json

Reads three tabs:
  "2026"              UAE entities (AED). VAT stripped (5%) unless the client is VAT-exclusive.
  "KSA- Entity"       ITCAN KSA (SAR, all VAT-inclusive 15%). Converted to AED at SAR_TO_AED.
  "Moon Tech - Entity" Moontech ROAS clients (AED, VAT flag column, USD amount, refunds in USD).

Only rows that can touch 2026 service months are kept (invoice dated 2026, or a 2025 invoice
whose description names a 2026 month). Cancelled invoices (status or amendment) are kept with
cancelled=true so the engine can show them but ignore them.
"""
import sys, json, re, datetime as dt
from openpyxl import load_workbook

SAR_TO_AED = 0.98
USD_TO_AED = 3.6725
VAT_EXCLUSIVE_2026 = ['vogacloset', 'temu', 'trendyol', 'farfetch', 'amazon']   # per Finance rule

def d(v):
    return v.strftime('%Y-%m-%d') if isinstance(v, (dt.date, dt.datetime)) else None

def cancelled(status, amend):
    s = (str(status or '') + ' ' + str(amend or '')).lower()
    return 'cancel' in s

def num(v):
    try: return float(v)
    except Exception: return 0.0

def main(path):
    wb = load_workbook(path, data_only=True)
    out = []
    # ---- 2026 tab
    ws = wb['2026']
    for r in ws.iter_rows(min_row=2, values_only=True):
        if not r[0] or not r[1]: continue
        client = re.sub(r'\s+', ' ', str(r[1])).strip()
        total = num(r[7])
        vat_ex = any(k in client.lower() for k in VAT_EXCLUSIVE_2026)
        out.append(dict(tab='2026', entity='ITCAN UAE / Al Taathir', inv=str(r[0]).strip(), client=client,
                        desc=str(r[2] or '').strip(), date=d(r[3]), gross=total, currency='AED',
                        vat='exclusive' if vat_ex else 'inclusive 5%',
                        net_aed=round(total if vat_ex else total / 1.05, 2),
                        status=str(r[8] or '').strip(), amend=str(r[9] or '').strip(),
                        cancelled=cancelled(r[8], r[9]), refund_aed=0.0, refund_date=None))
    # ---- KSA tab
    ws = wb['KSA- Entity']
    for r in ws.iter_rows(min_row=2, values_only=True):
        if not r[0] or not r[1] or not r[3]: continue
        if r[3].year < 2026 and '2026' not in str(r[2] or ''): continue
        client = re.sub(r'\s+', ' ', str(r[1])).strip(); total = num(r[7])
        out.append(dict(tab='KSA- Entity', entity='ITCAN KSA', inv=str(r[0]).replace('.0', '').strip(), client=client,
                        desc=str(r[2] or '').strip(), date=d(r[3]), gross=total, currency='SAR', vat='inclusive 15%',
                        net_aed=round(total / 1.15 * SAR_TO_AED, 2), status=str(r[8] or '').strip(),
                        amend=str(r[9] or '').strip(), cancelled=cancelled(r[8], r[9]), refund_aed=0.0, refund_date=None))
    # ---- Moon Tech tab (ROAS)
    ws = wb['Moon Tech - Entity']
    for r in ws.iter_rows(min_row=2, values_only=True):
        if not r[0] or not r[1] or not r[6]: continue
        if r[6].year < 2026 and '2026' not in str(r[3] or ''): continue
        client = re.sub(r'\s+', ' ', str(r[1])).strip(); brand = re.sub(r'\s+', ' ', str(r[2] or '')).strip()
        total = num(r[10]); vatflag = str(r[13] or '').lower()
        incl = 'incl' in vatflag
        ref_usd = num(r[15]); ref_aed = round(ref_usd * USD_TO_AED, 2) if ref_usd else 0.0
        out.append(dict(tab='Moon Tech - Entity', entity='Moontech', inv=str(r[0]).strip(), client=client, brand=brand,
                        desc=str(r[3] or '').strip(), date=d(r[6]), gross=total, currency='AED',
                        vat='inclusive 5%' if incl else 'exclusive', usd=num(r[14]),
                        net_aed=round(total / 1.05 if incl else total, 2), status=str(r[11] or '').strip(),
                        amend=str(r[20] or '').strip(), cancelled=cancelled(r[11], r[20]),
                        refund_aed=ref_aed, refund_date=d(r[21])))
    json.dump(out, open('inputs/invoices_2026.json', 'w'), indent=1, ensure_ascii=False)
    print(len(out), 'invoices written to inputs/invoices_2026.json')

if __name__ == '__main__':
    main(sys.argv[1])
