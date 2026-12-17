"""Revenue Control 2026 - data build.

    python3 build_data.py            -> writes ../data/data.json

Inputs (build/inputs/):
  roi/2026-MM.txt         ROI dashboard client extract per month (D5 / reporting-day numbers)
  d5_overrides.json       reporting-day values not taken from the ROI extract (Ounass, Level Shoes INF)
  invoices_2026.json      invoice LINES from the ledgers (run extract_ledgers.py; QuickBooks x3 + Zoho KSA). extract_receivables.py
                          produces the same file from the receivables sheet and is kept only for the audit comparison
  client_map.json         receivables client/brand -> dashboard client, group allocations, ROAS duals
  live_pnl.json           static channel lines + cost lines from the Live P&L tabs

Rules implemented (Finance rules, Dec 2026):
  * D5 = client-wise numbers on reporting day. Channel total (Live P&L) - D5 total = plug, split 50/50.
  * Commission clients: tracked when the service month named in the invoice description is invoiced.
      - full month invoiced: Tracked = D5, Variance = Invoice - D5 (can be negative)
      - partial invoice ("(1-15)", "PART-1", "(I)") below D5: Tracked = Invoice, remainder stays Unconfirmed
      - one invoice for several months: FIFO - oldest open balance first; excess -> last month's variance.
        Spans that include 2025 months: 2026 months filled FIFO, the excess belongs to 2025 (flagged).
      - not invoiced: stays Unconfirmed.
  * ROAS clients (Moon Tech - Entity tab): prepaid; Tracked = D5 once the month ends, Invoice = all invoices
    for that month (service month from description), refunds reduce Invoice only.
  * Variances: MT-only rows (ROAS + Ounass) 100% Moontech; others split 50/50 Moontech / ITCAN.
  * All amounts AED, VAT-exclusive, taken from the ledger line (QuickBooks line amounts are net; Zoho sub-total is net). SAR -> AED 0.98.
  * Service month and brand are read from each ledger line (Alshaya and Al Yasra invoices carry one line per brand and month).
  * Every posted invoice in the ledger counts, whatever the receivables sheet says; credit notes reduce Invoice only. Dec-dated invoices for Jan-Nov count.
  * Intercompany invoices and KSA non-performance income (software resale, projects) are excluded.
"""
import json, re, os, glob, datetime as dt
from collections import defaultdict, OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
INP = os.path.join(HERE, 'inputs')
OUT = os.path.join(HERE, '..', 'data', 'data.json')
MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov']
NM = len(MON)                       # months in scope (Jan..Nov)
MONTH_RX = r'(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)'
MIDX = {'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6, 'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12}

cmap = json.load(open(os.path.join(INP, 'client_map.json')))
ovr = json.load(open(os.path.join(INP, 'd5_overrides.json')))
invoices = json.load(open(os.path.join(INP, 'invoices_2026.json')))
live = json.load(open(os.path.join(INP, 'live_pnl.json')))
iovr = {k: v for k, v in json.load(open(os.path.join(INP, 'invoice_overrides.json'))).items() if not k.startswith('_')}
flags = []
def flag(kind, msg, **kw): flags.append(dict(kind=kind, msg=msg, **kw))

# ------------------------------------------------------------------ 1. ROI dashboard -> D5
ALIAS = {
 'adidas - rakuten': 'Adidas Rakuten', 'alhabib': 'Al Habib', 'al habib - gz': 'Al Habib', 'all birds': 'Allbirds',
 'arte madrid mt': 'ARTE Madrid MT', 'artē madrid': 'ARTE Madrid', 'aïza': 'AIZA', 'bath and body works': 'BBW', 'bath & body works': 'BBW',
 'charlotte tilburry': 'Charlotte Tilbury', 'dabdoob - gz': 'Dabdoob GZ', 'dabdoob gz': 'Dabdoob GZ', 'faces - arabylinks': 'Faces Arabylinks',
 'footlocker - 627': 'Footlocker', 'foot locker': 'Footlocker', 'golden scent': 'Goldenscent', 'goldenscent - fm': 'Goldenscent', 'goldscent - fm': 'Goldenscent',
 'goldenscent - mt': 'Goldenscent MT', 'goldenscent mt': 'Goldenscent MT', 'iherbads': 'iHerb', 'iherb': 'iHerb', 'justhype': 'JustHype', 'just hype': 'JustHype',
 'level': 'Level Shoes', 'levels shoes': 'Level Shoes', 'level shoes (pref)': 'Level Shoes', 'level shoes (perf)': 'Level Shoes', 'level shoes (inf)': 'Level Shoes',
 'm&p': 'Mamas & Papas', 'metrobrazil': 'Metro Brazil', 'metro brazil mt': 'Metro Brazil MT', 'mother care': 'Mothercare', 'mumz': 'Mumzworld',
 'namshi - gz': 'Namshi GZ', 'namshi-gz': 'Namshi GZ', 'namshi': 'Namshi GZ', 'nice one': 'Niceone', 'noon - gz': 'Noon GZ', 'noon-gz': 'Noon GZ',
 'ounass.': 'Ounass', 'purenbio- fons and splender': 'Purenbio F&S', 'purenbio f&s mt': 'Purenbio F&S MT', 'reef perfumes - gz': 'Reef',
 'sun & sands sports': 'Sun & Sand Sports', 'sun and sand sports': 'Sun & Sand Sports', 'under 500': 'Under 500', 'victorias secret': "Victoria's Secret",
 'ulta beauty (alshaya)': 'Ulta Beauty', 'ulta beauty - alshaya': 'Ulta Beauty', 'ulta beauty (al shaya)': 'Ulta Beauty', 'rightbite (kitopi)': 'Rightbite',
 'anfasik': 'Anfasic', 'toucheprive': 'Touche Prive MT', 'yahala itcan': 'YaHala MT', '6th street gz': '6th Street GZ', 'sulinda': 'Sulinda',
 'riva perf': 'Riva', 'to you': 'ToYou', 'nayomi dreams': 'Nayomi Dream', 'shop studio earth': 'Studio Earth', 'dkny- alyasra': 'DKNY MT',
 'dkny- alyasra-mt': 'DKNY MT', 'wheelsbikes': 'Wheels Bikes', 'arjaa al-mawsim trading company -rj': 'Rj MT', 'mason safqa -mt': 'Maison Safqa MT',
}
PERF_CH = ['Postpaid Clients', 'Prepaid Clients', 'CPX CLIENTS', 'Coupon Rush Clients', 'Code 71 Clients', 'SSC CLIENTS', 'SSC x CPX', 'Unassigned']
INF_CH, DIG_CH = 'INF Marketing Clients', 'Digital Marketing Clients'
ROAS_DUAL = set(cmap['roas_dual'])
ROI_ALIAS = cmap['roi_alias']
INF_SPLIT = set(cmap['inf_split_clients'])
MT_ONLY = set(cmap['moontech_only'])

def canon(n):
    k = re.sub(r'\s+', ' ', n.strip()).lower()
    c = ALIAS.get(k, n.strip())
    return ROI_ALIAS.get(c, c)

def d5_client(c):
    """Dashboard name -> D5 client key. '<x> MT' merges into x unless x is a dual (commission + ROAS) client."""
    m = re.match(r'^(.*?)\s*-?\s*MT$', c, flags=re.I)
    if m:
        base = m.group(1).strip()
        return base + ' MT' if base in ROAS_DUAL else base
    return c

roas_clients = set(cmap['receivables_moontech_brand'].values())   # ROAS rows

def load_roi(path):
    rows = []
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if not line or '|' not in line: continue
        name, rest = line.split('|', 1); name = name.strip()
        if name.startswith('Total') or re.match(r'^[A-Z][a-z]+ ALL( \+ SSC)?$', name): continue
        d = {}
        for part in rest.split(','):
            if ':' in part:
                k, v = part.rsplit(':', 1); d[k.strip()] = float(v.strip())
        rows.append((name, d))
    return rows

# d5[client][month] = {'ch': {channel: v}, 'raw_names': set}
d5 = defaultdict(lambda: defaultdict(lambda: {'ch': defaultdict(float), 'names': set()}))
for f in sorted(glob.glob(os.path.join(INP, 'roi', '2026-*.txt'))):
    m = int(os.path.basename(f)[5:7])
    if m > NM: continue
    for name, d in load_roi(f):
        c = d5_client(canon(name)); r = d5[c][m]; r['names'].add(name)
        for ch, v in d.items(): r['ch'][ch] += v

def stream_of_channel(ch):
    return 'inf' if ch == INF_CH else ('dig' if ch == DIG_CH else 'perf')

# apply overrides
for client, o in ovr.items():
    if client.startswith('_'): continue
    for m in range(1, NM + 1):
        r = d5[client][m]['ch']
        inf = r.get(INF_CH, 0.0)
        if 'inf' in o and str(m) in o['inf']:
            inf = float(o['inf'][str(m)]); r[INF_CH] = inf
        perf_target = None
        if 'total' in o and str(m) in o['total']: perf_target = float(o['total'][str(m)]) - inf
        if 'perf' in o and str(m) in o['perf']: perf_target = float(o['perf'][str(m)])
        if perf_target is not None:
            cur = sum(v for ch, v in r.items() if stream_of_channel(ch) == 'perf')
            if cur > 0:
                for ch in list(r):
                    if stream_of_channel(ch) == 'perf': r[ch] = r[ch] * perf_target / cur
            else:
                r['Postpaid Clients'] = perf_target

# row key: (client, stream) ; stream = 'perf'/'inf' for INF_SPLIT clients else 'all'
def row_key(client, stream):
    return (client, stream if client in INF_SPLIT else 'all')

D5 = defaultdict(lambda: [0.0] * (NM + 1))         # row -> [0, m1..m11]
D5CH = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))  # row -> m -> channel -> v
for client, months in d5.items():
    for m, r in months.items():
        for ch, v in r['ch'].items():
            if abs(v) < 0.005: continue
            k = row_key(client, stream_of_channel(ch))
            D5[k][m] += v; D5CH[k][m][ch] += v

def is_roas(client): return client in roas_clients
def is_mt(client): return is_roas(client) or client in MT_ONLY   # variances 100% Moontech

# ------------------------------------------------------------------ 2. invoices -> rows
def parse_months(desc, inv_date):
    """Return (sorted list of (year, month), partial_flag, note). Months named in the description; year taken from the
    next year token; '-', 'till', 'to' between two months = range."""
    s = desc.lower().replace('–', '-').replace('—', '-').replace('fenruary', 'february').replace('spetember', 'september').replace('sept ', 'sep ')
    # numeric dates: 'Push Date: 6/24/2026' (m/d/yyyy) or '30.06.2025 - 14.01.2026' (d.m.yyyy)
    nd = [(int(y), int(m)) for m, d_, y in re.findall(r'\b(\d{1,2})/(\d{1,2})/(20\d\d)\b', s)] + [(int(y), int(m)) for d_, m, y in re.findall(r'\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b', s)]
    if nd and not re.search(MONTH_RX, s):
        lo, hi = min(nd), max(nd); months = []; cur = lo
        while cur <= hi:
            months.append(cur); cur = (cur[0] + (cur[1] == 12), cur[1] % 12 + 1)
        return months, False, ''
    toks = []
    for mo in re.finditer(r'(20\d\d)|' + MONTH_RX + r'\b|(-|\btill\b|\bto\b|\bthrough\b)', s):
        if mo.group(1): toks.append(('Y', int(mo.group(1))))
        elif mo.group(2): toks.append(('M', MIDX[mo.group(2)[:3]]))
        else: toks.append(('R', None))
    months = []; pending = []; last_year = None
    for t, v in toks:
        if t == 'M': pending.append(v)
        elif t == 'Y':
            last_year = v
            months += [(v, p) for p in pending]; pending = []
    if pending:
        y = last_year or int(inv_date[:4]); months += [(y, p) for p in pending]
    # ranges: month R month
    seq = [(t, v) for t, v in toks if t != 'Y']
    expanded = set(months); mi = 0; mpos = []
    for i, (t, v) in enumerate(seq):
        if t == 'M': mpos.append(i)
    ym = dict()  # position -> (y,m) in order
    order = [ym for ym in months]
    for j, i in enumerate(mpos): ym[i] = order[j] if j < len(order) else None
    for j in range(len(mpos) - 1):
        a, b = mpos[j], mpos[j + 1]
        if b == a + 2 and seq[a + 1][0] == 'R' and ym.get(a) and ym.get(b):
            (y1, m1), (y2, m2) = ym[a], ym[b]
            cur = (y1, m1)
            while cur != (y2, m2) and (cur[0] * 12 + cur[1]) < (y2 * 12 + m2):
                cur = (cur[0] + (cur[1] == 12), cur[1] % 12 + 1); expanded.add(cur)
    months = sorted(expanded)
    partial = bool(re.search(r'\(\s*\d+\s*-\s*\d+|part\s*-?\s*\d|\((i|ii|iii)\)|\b(ii|iii)\b|\(\d+(st|nd|rd|th)', s))
    note = ''
    if not months:
        y, mth = int(inv_date[:4]), int(inv_date[5:7]); months = [(y, mth)]; note = 'no service month in description - invoice date used'
    return months, partial, note

LEDGER = any(i['tab'].startswith('QBO') or i['tab'] == 'Zoho KSA' for i in invoices)
def map_ledger(inv):
    key = inv.get('brand') or inv['client']
    if inv.get('brand') and key in cmap['ledger_brands']: tgt = cmap['ledger_brands'][key]
    elif inv['tab'] == 'QBO Moontech' and inv['client'] in cmap.get('ledger_customers_moontech_dual', {}): tgt = cmap['ledger_customers_moontech_dual'][inv['client']]
    elif key in cmap['ledger_customers']: tgt = cmap['ledger_customers'][key]
    else:
        flag('unmapped', f"ledger customer/brand '{key}' ({inv['tab']}) not in client_map - kept under its own name", inv=inv['inv']); tgt = key
    if inv['tab'] == 'QBO Moontech' and isinstance(tgt, str): roas_clients.add(tgt)
    return tgt
def map_invoice(inv):
    """-> dashboard client (str) or {'group': [...]} for pro-rata allocation."""
    if inv['tab'].startswith('QBO') or inv['tab'] == 'Zoho KSA': return map_ledger(inv)
    if inv['tab'] == 'Moon Tech - Entity':
        tgt = cmap['receivables_moontech_brand'].get(inv.get('brand', ''))
        if tgt is None:
            flag('unmapped', f"Moon Tech brand '{inv.get('brand')}' not in client_map", inv=inv['inv']); tgt = inv.get('brand') or inv['client']
            roas_clients.add(tgt)
        return tgt
    tgt = cmap['receivables_2026'].get(inv['client'])
    if tgt is None:
        for k, v in cmap['receivables_2026'].items():
            if k.lower() == inv['client'].lower(): tgt = v; break
    if tgt is None:
        flag('unmapped', f"receivables client '{inv['client']}' not in client_map - kept under its own name", inv=inv['inv']); tgt = inv['client']
    return tgt

def stream_for(client, desc, item=None):
    if client not in INF_SPLIT: return 'all'
    if item: return 'inf' if 'influencer' in item.lower() else 'perf'
    d = desc.lower()
    return 'inf' if ('influencer marketing' in d or 'influencer name' in d or '(inf)' in d) else 'perf'

# state
TRK = defaultdict(lambda: [0.0] * (NM + 1))
INV = defaultdict(lambda: [0.0] * (NM + 1))
LINES = defaultdict(lambda: defaultdict(list))     # row -> m -> invoice lines shown in the drill-down
PARTIAL = defaultdict(lambda: [False] * (NM + 1))   # row -> m -> any partial invoice
FULL = defaultdict(lambda: [False] * (NM + 1))      # row -> m -> any full-month invoice
prior_year = []

def allot_commission(key, amt, months, inv, partial, share_note):
    m26 = [m for (y, m) in months if y == 2026 and m <= NM]
    has_prior = any(y < 2026 for y, m in months)
    has_dec = any((y == 2026 and m > NM) or y > 2026 for y, m in months)
    tag = share_note
    if not m26:
        if has_dec: flag('dec', f"{inv['inv']} {inv['client']}: December 2026 service - outside Jan-Nov scope", inv=inv['inv'], amount=amt)
        elif has_prior: prior_year.append(dict(inv=inv['inv'], client=inv['client'], desc=inv['desc'], amount=amt, note='2025 service month(s) only'))
        return
    if amt < 0:
        m = m26[-1]; INV[key][m] += amt
        LINES[key][m].append(dict(inv=inv['inv'], date=inv['date'], desc=inv['desc'], amount=round(amt, 2), status='Credit memo', note='credit note - reduces Invoice only'))
        return
    if len(m26) == 1 and not has_prior:
        m = m26[0]; INV[key][m] += amt
        if partial:
            PARTIAL[key][m] = True
            if not FULL[key][m]: TRK[key][m] = min(D5[key][m], max(TRK[key][m], INV[key][m]))
        else:
            FULL[key][m] = True; TRK[key][m] = D5[key][m]
        LINES[key][m].append(dict(inv=inv['inv'], date=inv['date'], desc=inv['desc'], amount=round(amt, 2), status=inv['status'], note=(tag + (' · ' + inv['override_note'] if inv.get('override_note') else '')).strip()))
        return
    # multi-month FIFO
    rem = amt; taken = {}
    for m in m26:
        open_bal = max(D5[key][m] - TRK[key][m], 0.0)
        take = min(open_bal, rem); TRK[key][m] += take; INV[key][m] += take; rem -= take; taken[m] = take
        FULL[key][m] = FULL[key][m] or (D5[key][m] - TRK[key][m] < 0.005)
    if rem > 0.005:
        if has_prior:
            prior_year.append(dict(inv=inv['inv'], client=inv['client'], desc=inv['desc'], amount=round(rem, 2),
                                   note='span includes 2025 months: 2026 months filled at D5 (FIFO), remainder assigned to 2025'))
            flag('prior', f"{inv['inv']} {inv['client']}: {inv['desc']} - {rem:,.0f} AED assigned to 2025 months", inv=inv['inv'], amount=round(rem, 2))
        else:
            INV[key][m26[-1]] += rem; taken[m26[-1]] = taken.get(m26[-1], 0) + rem
    for m, t in taken.items():
        if t > 0.005:
            LINES[key][m].append(dict(inv=inv['inv'], date=inv['date'], desc=inv['desc'], amount=round(t, 2), status=inv['status'],
                                      note=('FIFO share of multi-month invoice ' + tag).strip() + (' · ' + inv['override_note'] if inv.get('override_note') else '')))

def allot_roas(key, amt, months, inv, share_note):
    cands = [m for (y, m) in months if y == 2026 and m <= NM]
    if not cands:
        if any(y == 2026 and m > NM for y, m in months): flag('dec', f"{inv['inv']} {inv['client']}: December 2026 - outside scope", inv=inv['inv'], amount=amt)
        else: prior_year.append(dict(inv=inv['inv'], client=inv['client'], desc=inv['desc'], amount=amt, note='2025 service month'))
        return
    m = cands[0]
    INV[key][m] += amt
    LINES[key][m].append(dict(inv=inv['inv'], date=inv['date'], desc=inv['desc'], amount=round(amt, 2), status=('Credit memo' if amt < 0 else inv['status']), note=(share_note + (' credit note - reduces Invoice only' if amt < 0 else '')).strip()))
    if inv.get('refund_aed'):
        INV[key][m] -= inv['refund_aed']
        LINES[key][m].append(dict(inv=inv['inv'] + ' refund', date=inv.get('refund_date'), desc='Refund (VAT excl.)', amount=round(-inv['refund_aed'], 2), status='Refund', note='reduces Invoice only'))
        flag('refund', f"{inv['inv']} {inv['client']}: refund {inv['refund_aed']:,.0f} AED netted against {MON[m-1]} invoice", inv=inv['inv'], amount=-inv['refund_aed'])

def apply_overrides(inv):
    o = iovr.get(f"{inv['inv']}#{inv.get('line')}") or iovr.get(inv['inv'])
    if o and (not o.get('match_date') or o['match_date'] == inv['date']):
        inv = dict(inv); inv['desc'] = o.get('desc', inv['desc']); inv['override_note'] = o.get('note', '')
        flag('override', f"{inv['inv']} {inv['client']}: description read as '{inv['desc']}' - {o.get('note','')}", inv=inv['inv'])
    return inv
invoices = [apply_overrides(i) for i in invoices]
def split_lines(inv):
    """An override may carry the invoice's own line items ('lines': [{'months':..., 'amount': gross}]) read from the PDF.
    The invoice is then matched line by line, each line with its own service month(s)."""
    o = iovr.get(f"{inv['inv']}#{inv.get('line')}") or iovr.get(inv['inv'])
    if not o or 'lines' not in o or (o.get('match_date') and o['match_date'] != inv['date']): return [inv]
    ratio = inv['net_aed'] / inv['gross'] if inv['gross'] else 1.0
    out = []
    for ln in o['lines']:
        c = dict(inv)
        if o.get('net'):                      # line amounts given VAT-exclusive (as printed on the tax invoice)
            ln = dict(ln); ln['amount'] = ln['amount'] / ratio if ratio else ln['amount']
        c['desc'] = ln['months'] + ' - ' + re.sub(r'(20\d\d|' + MONTH_RX + r'\b|\s-\s|\btill\b|\bto\b)', ' ', inv['desc'].lower()).strip(' -,'); c['gross'] = ln['amount']; c['net_aed'] = round(ln['amount'] * ratio, 2); c['refund_aed'] = 0.0
        c['override_note'] = 'line item read from the invoice PDF'; out.append(c)
    if abs(sum(c['gross'] for c in out) - inv['gross']) > 1: flag('override', f"{inv['inv']}: invoice PDF total {sum(c['gross'] for c in out):,.2f} differs from the receivables sheet total {inv['gross']:,.2f} - the PDF is used; update the receivables sheet", inv=inv['inv'])
    flag('override', f"{inv['inv']} {inv['client']}: split into {len(out)} line items from the invoice PDF - {o.get('note','')}", inv=inv['inv'])
    return out
invoices = [c for i in invoices for c in split_lines(i)]
def n_months_2026(inv):
    ms, _, _ = parse_months(inv['desc'], inv['date']); return len([1 for y, m in ms if y == 2026 and m <= NM]) + (10 if any(y < 2026 for y, m in ms) else 0)
# single-month invoices anchor their month; multi-month / prior-year spans fill the remaining open balances afterwards (FIFO)
excluded_other = [i for i in invoices if i.get('kind') == 'other']
invoices = [i for i in invoices if i.get('kind') != 'other']
for inv in sorted(invoices, key=lambda i: (n_months_2026(i) > 1, i['date'] or '9999', i['inv'])):
    if inv['cancelled']:
        flag('cancelled', f"{inv['inv']} {inv['client']}: cancelled - ignored ({inv['amend'] or inv['status']})", inv=inv['inv'], amount=inv['net_aed']); continue
    tgt = map_invoice(inv)
    months, partial, note = parse_months(inv['desc'], inv['date'])
    if note: flag('parse', f"{inv['inv']} {inv['client']}: '{inv['desc']}' - {note}", inv=inv['inv'])
    amt = inv['net_aed']
    if isinstance(tgt, dict):                 # group invoice -> pro rata on brands' D5 for the service months
        m26 = [m for (y, m) in months if y == 2026 and m <= NM] or [int(inv['date'][5:7])]
        w = {b: sum(max(D5[row_key(b, 'perf')][m], 0) for m in m26 if m <= NM) for b in tgt['group']}
        tot = sum(w.values())
        if tot <= 0:
            key = row_key(inv['client'], 'perf'); allot_commission(key, amt, months, inv, partial, 'group invoice - no brand D5 to allocate to')
            flag('group', f"{inv['inv']} {inv['client']}: no D5 on the brands for {inv['desc']} - kept on the group name", inv=inv['inv'], amount=amt)
            continue
        for b, wb in w.items():
            if wb <= 0: continue
            share = amt * wb / tot
            allot_commission(row_key(b, 'perf'), share, months, inv, partial, f'pro-rata share ({wb/tot:.1%}) of group invoice {inv["client"]}')
        continue
    client = tgt
    if is_roas(client):
        allot_roas(row_key(client, 'all'), amt, months, inv, '')
    else:
        allot_commission(row_key(client, stream_for(client, inv['desc'], inv.get('item'))), amt, months, inv, partial, '')

# close out months: commission full-month invoiced -> tracked = D5; partial below D5 -> tracked = invoice; ROAS -> tracked = D5
keys = set(D5) | set(INV)
for k in keys:
    client = k[0]
    for m in range(1, NM + 1):
        if is_roas(client):
            TRK[k][m] = D5[k][m]
        elif FULL[k][m]:
            TRK[k][m] = D5[k][m]
        elif PARTIAL[k][m]:
            TRK[k][m] = min(D5[k][m], max(TRK[k][m], INV[k][m]))
        elif INV[k][m] and not LINES[k][m]:
            TRK[k][m] = D5[k][m]
        if TRK[k][m] > D5[k][m] + 0.005: TRK[k][m] = D5[k][m]

# ------------------------------------------------------------------ 3. assemble reports
def label(k):
    c, s = k
    return c if s == 'all' else f"{c} ({'Inf' if s == 'inf' else 'Perf'})"
def ctype(client): return 'ROAS' if is_roas(client) else 'Commission'

income_months = []; var_rows = []
for m in range(1, NM + 1):
    rows = []
    for k in sorted(keys, key=lambda k: -(abs(D5[k][m]) + abs(INV[k][m]))):
        d, t, i = D5[k][m], TRK[k][m], INV[k][m]
        if abs(d) < 0.005 and abs(i) < 0.005 and abs(t) < 0.005: continue
        unc = d - t; var = i - t
        status = 'Not invoiced' if (abs(t) < 0.005 and abs(i) < 0.005 and not is_roas(k[0])) else ('Partially invoiced' if unc > 0.005 and i > 0 else ('Tracked' if abs(unc) < 0.005 else 'Open'))
        if is_roas(k[0]) and abs(i) < 0.005: status = 'Month ended - no invoice'
        rows.append(dict(client=label(k), type=ctype(k[0]), mt=is_mt(k[0]), d5=round(d, 2), unconfirmed=round(unc, 2), tracked=round(t, 2),
                         invoiced=round(i, 2), variance=round(var, 2), status=status, lines=LINES[k][m]))
        if abs(t) > 0.005 or abs(i) > 0.005:
            var_rows.append(dict(m=m, client=label(k), type=ctype(k[0]), mt=is_mt(k[0]), invoiced=round(i, 2), tracked=round(t, 2), variance=round(var, 2)))
    tot = dict(d5=sum(r['d5'] for r in rows), unconfirmed=sum(r['unconfirmed'] for r in rows), tracked=sum(r['tracked'] for r in rows),
               invoiced=sum(r['invoiced'] for r in rows), variance=sum(r['variance'] for r in rows),
               variance_mt=sum(r['variance'] for r in rows if r['mt']), variance_non_mt=sum(r['variance'] for r in rows if not r['mt']))
    income_months.append(dict(m=MON[m - 1], rows=rows, totals={k: round(v, 2) for k, v in tot.items()}))

# D5 report
d5_months = []
for m in range(1, NM + 1):
    rows = []
    for k in sorted(D5, key=lambda k: -abs(D5[k][m])):
        if abs(D5[k][m]) < 0.005: continue
        rows.append(dict(client=label(k), type=ctype(k[0]), mt=is_mt(k[0]), channels={ch: round(v, 2) for ch, v in D5CH[k][m].items() if abs(v) > 0.005}, total=round(D5[k][m], 2)))
    bych = defaultdict(float)
    for r in rows:
        for ch, v in r['channels'].items(): bych[ch] += v
    d5_months.append(dict(m=MON[m - 1], rows=rows, by_channel={k: round(v, 2) for k, v in bych.items()}, total=round(sum(r['total'] for r in rows), 2)))

# P&L to GP
def pnl(entity_key, share_plug, mt_var):
    e = live[entity_key]; out = []
    for mi in range(NM):
        ch = {k: v[mi] for k, v in e['channels'].items()}; chtot = sum(ch.values())
        t = income_months[mi]['totals']
        plug = share_plug[mi]; v_non = t['variance_non_mt'] / 2; v_mt = t['variance_mt'] if mt_var else 0.0
        sales = chtot - plug + v_non + v_mt
        costs = {k: v[mi] for k, v in e['costs'].items()}; ctot = e['cost_total'][mi]
        gp = sales - ctot
        out.append(dict(m=MON[mi], channels=ch, channel_total=round(chtot, 2), plug=round(plug, 2), variances_split=round(v_non, 2), variances_mt=round(v_mt, 2),
                        variances=round(v_non + v_mt, 2), sales=round(sales, 2), costs=costs, cost_total=round(ctot, 2), gross_profit=round(gp, 2),
                        gpm=round(gp / sales, 4) if sales else 0, current_sales=e['current']['sales'][mi], current_variances=e['current']['variances'][mi],
                        current_gp=e['current']['gp'][mi]))
    return out
ch_tot = [sum(v[mi] for v in live['moontech']['channels'].values()) + sum(v[mi] for v in live['itcan']['channels'].values()) for mi in range(NM)]
plug = [ch_tot[mi] - income_months[mi]['totals']['d5'] for mi in range(NM)]
half = [p / 2 for p in plug]
pnl_mt = pnl('moontech', half, True); pnl_it = pnl('itcan', half, False)
bridge = [dict(m=MON[mi], channel_total=round(ch_tot[mi], 2), d5_total=income_months[mi]['totals']['d5'], plug=round(plug[mi], 2)) for mi in range(NM)]

# Moontech revenue model (Moontech channels only)
def base_name(c): return re.sub(r'\s+MT$', '', c)
model = defaultdict(lambda: defaultdict(lambda: {'Moon': 0.0, 'INF MP': 0.0, 'Cost Plus': 0.0}))
OUN_EXCESS = defaultdict(float)
for m in range(1, NM + 1):
    agg = defaultdict(lambda: defaultdict(float)); mtflag = {}
    for k in D5:
        g = base_name(k[0])
        for ch, v in D5CH[k][m].items(): agg[g][ch] += v
        if is_mt(k[0]): mtflag[g] = True
    for g, chs in agg.items():
        moon, infmp, cp, un = chs.get('Postpaid Clients', 0), chs.get('Prepaid Clients', 0), chs.get(INF_CH, 0), chs.get('Unassigned', 0)
        if g == 'Ounass':
            kp, ki = row_key('Ounass', 'perf'), row_key('Ounass', 'inf')
            perf_trk = TRK[kp][m] if TRK[kp][m] else D5[kp][m]
            rm = moon / (moon + infmp) if (moon + infmp) > 0 else 0.6
            moon_v, inf_v = perf_trk * rm, perf_trk * (1 - rm)
            excess = INV[kp][m] - TRK[kp][m] if m <= 9 else 0.0         # Jan-Sep closed at invoiced value; Oct/Nov carried at tracked
            OUN_EXCESS[m] = excess
            moon_v += 0.6 * excess; inf_v += 0.4 * excess; cp_v = D5[ki][m]
        else:
            if abs(un) >= 0.005:
                if moon + infmp > 0: moon_v, inf_v = moon + un * moon / (moon + infmp), infmp + un * infmp / (moon + infmp)
                elif mtflag.get(g): moon_v, inf_v = moon + un, infmp
                else: moon_v, inf_v = moon, infmp            # unassigned on a CPX-side client stays out of the MT model
            else: moon_v, inf_v = moon, infmp
            cp_v = cp
        if abs(moon_v) + abs(inf_v) + abs(cp_v) < 0.5: continue
        model[g][m] = {'Moon': round(moon_v, 2), 'INF MP': round(inf_v, 2), 'Cost Plus': round(cp_v, 2)}
mt_clients = sorted(model, key=lambda g: -sum(sum(v.values()) for v in model[g].values()))
mt_model = [dict(client=g, mt=bool(any(is_mt(k[0]) for k in D5 if base_name(k[0]) == g)), months={str(m): model[g][m] for m in range(1, NM + 1) if m in model[g]},
                 total=round(sum(sum(v.values()) for v in model[g].values()), 2)) for g in mt_clients]

# Moontech model -> Moontech P&L reconciliation (per month)
mt_reco = []
for mi in range(NM):
    m = mi + 1
    model_tot = sum(sum(model[g][m].values()) for g in model if m in model[g])
    oun_x = OUN_EXCESS.get(m, 0.0)
    d5_mt = model_tot - oun_x
    ch_mt = pnl_mt[mi]['channel_total']
    rows = income_months[mi]['rows']
    v_roas = sum(r['variance'] for r in rows if r['type'] == 'ROAS')
    v_oun = sum(r['variance'] for r in rows if r['client'].startswith('Ounass'))
    v_mt_other = income_months[mi]['totals']['variance_mt'] - v_roas - v_oun
    v_shared = income_months[mi]['totals']['variance_non_mt'] / 2
    pl = pnl_mt[mi]['sales']
    mt_reco.append(dict(m=MON[mi], model=round(model_tot, 2), ounass_reverse=round(-oun_x, 2), d5_mt=round(d5_mt, 2), channel_gap=round(ch_mt - d5_mt, 2), plug_share=round(-plug[mi] / 2, 2),
                        roas_lag=round(v_roas, 2), ounass_adj=round(v_oun - oun_x, 2), mt_other=round(v_mt_other, 2), shared_adj=round(v_shared, 2), pnl=round(pl, 2),
                        check=round(d5_mt + (ch_mt - d5_mt) - plug[mi] / 2 + v_roas + v_oun + v_mt_other + v_shared - pl, 2),
                        roas_billed=round(sum(r['invoiced'] for r in rows if r['type'] == 'ROAS'), 2), roas_tracked=round(sum(r['tracked'] for r in rows if r['type'] == 'ROAS'), 2)))

# variances summary
var_months = []
for mi in range(NM):
    t = income_months[mi]['totals']
    var_months.append(dict(m=MON[mi], invoiced=t['invoiced'], tracked=t['tracked'], variance=t['variance'], variance_mt=t['variance_mt'], variance_non_mt=t['variance_non_mt'],
                           to_moontech=round(t['variance_mt'] + t['variance_non_mt'] / 2, 2), to_itcan=round(t['variance_non_mt'] / 2, 2),
                           current_moontech=live['moontech']['current']['variances'][mi], current_itcan=live['itcan']['current']['variances'][mi]))

# invoices whose months we could not evidence from the line itself (several months on one ledger line, no override)
pending = []
for inv in invoices:
    if inv['cancelled'] or inv.get('override_note') or inv.get('kind') == 'other': continue
    ms, _, _ = parse_months(inv['desc'], inv['date'])
    if len(ms) > 1 and any(y == 2026 and m <= NM for y, m in ms):
        pending.append(dict(inv=inv['inv'], client=inv['client'], date=inv['date'], desc=inv['desc'], gross=inv['gross'], net_aed=inv['net_aed'],
                            source='one ledger line covering several months - FIFO rule applied'))

# ---------------- ledger audit: receivables sheet vs ledgers, VAT treatment, exclusions
audit = dict(sheet_vs_ledger=[], vat=[], excluded=[], interco=[])
try:
    sheet = json.load(open(os.path.join(INP, 'invoices_2026_receivables_sheet.json')))
    normn = lambda v: re.sub(r'[\s\-]+', '', str(v)).upper().replace('.0', '')
    led = defaultdict(lambda: dict(net=0.0, gross=0.0, client='', date='', tab='', vat=set(), num=''))
    for i in invoices + excluded_other:
        if i['tab'] == 'Moon Tech - Entity' or i['tab'] in ('2026', 'KSA- Entity'): continue
        k = normn(i['inv']); L = led[k]; L['net'] += i['net_aed']; L['gross'] += i['gross']; L['client'] = i['client']; L['date'] = i['date']; L['tab'] = i['tab']; L['vat'].add(i['vat']); L['num'] = i['inv']
    sh = {}
    for i in sheet:
        k = normn(i['inv']); sh.setdefault(k, dict(net=0.0, gross=0.0, client=i['client'], date=i['date'], tab=i['tab'])); sh[k]['net'] += i['net_aed']; sh[k]['gross'] += i['gross']
    for k, L in led.items():
        if k not in sh: audit['sheet_vs_ledger'].append(dict(kind='Not in receivables sheet', inv=L['num'], client=L['client'], date=L['date'], ledger=L['tab'], ledger_net=round(L['net'], 2), sheet_net=None))
        else:
            S = sh[k]
            if abs(S['gross'] - L['gross']) > 1 and L['tab'] != 'Zoho KSA': audit['sheet_vs_ledger'].append(dict(kind='Amount differs', inv=L['num'], client=L['client'], date=L['date'], ledger=L['tab'], ledger_net=round(L['net'], 2), sheet_net=round(S['net'], 2), ledger_gross=round(L['gross'], 2), sheet_gross=round(S['gross'], 2)))
            elif abs(S['net'] - L['net']) > 1: audit['sheet_vs_ledger'].append(dict(kind='VAT treatment differs', inv=L['num'], client=L['client'], date=L['date'], ledger=L['tab'], ledger_net=round(L['net'], 2), sheet_net=round(S['net'], 2), vat=', '.join(sorted(str(v) for v in L['vat']))))
    for k, S in sh.items():
        if k not in led: audit['sheet_vs_ledger'].append(dict(kind='In sheet, not in ledger', inv=k, client=S['client'], date=S['date'], ledger=S['tab'], ledger_net=None, sheet_net=round(S['net'], 2)))
except FileNotFoundError:
    pass
arules = json.load(open(os.path.join(INP, 'audit_rules.json')))
unusual = []
for mi, mm in enumerate(income_months):
    for r in mm['rows']:
        v, t, i = r['variance'], r['tracked'], r['invoiced']
        rule = arules['clients'].get(r['client'])
        if rule:
            if v > rule['max_pos']: why = f"+{v:,.0f} is above the {rule['max_pos']:,.0f} that the known buffer explains"
            elif v < rule.get('min_neg', 0): why = 'negative variance on a client that is tracked with a prudence buffer - invoice below tracked'
            else: continue
            unusual.append(dict(m=MON[mi], client=r['client'], type=r['type'], d5=r['d5'], tracked=t, invoiced=i, variance=v, pct=(v / t if t else None), why=why, note=rule.get('note', '')))
            continue
        d = arules['default']
        if abs(v) < d['min_abs']: continue
        if t and abs(v) < d['min_pct'] * abs(t): continue
        if r['type'] == 'ROAS' and v < 0 and abs(i) < 0.005: why = 'ROAS month ended with no invoice - tracked revenue not billed'
        elif not t: why = 'invoiced with nothing tracked on reporting day (client/month missing from D5)'
        elif v > 0: why = f"invoice {v / t:.0%} above tracked"
        else: why = f"invoice {abs(v) / t:.0%} below tracked"
        unusual.append(dict(m=MON[mi], client=r['client'], type=r['type'], d5=r['d5'], tracked=t, invoiced=i, variance=v, pct=(v / t if t else None), why=why, note=''))
unusual.sort(key=lambda x: -abs(x['variance']))
audit['unusual'] = unusual
# ---------------- Look out: are we collecting what we track, and posting what we track?
LOOK_CUM = arules.get('lookout', {}).get('cumulative_variance', 30000)
LOOK_AGE_DAYS = arules.get('lookout', {}).get('uncollected_after_days', 60)
LOOK_MIN_UNC = arules.get('lookout', {}).get('uncollected_min', 5000)
asof = dt.date(2026, 12, 16)
lookout = []
byc = defaultdict(lambda: dict(tracked=0.0, invoiced=0.0, variance=0.0, d5=0.0, months=[], unc=[], type='', mt=False))
for mi, mm in enumerate(income_months):
    for r in mm['rows']:
        c = byc[r['client']]; c['type'] = r['type']; c['mt'] = r['mt']
        for k in ('tracked', 'invoiced', 'variance', 'd5'): c[k] += r[k]
        if abs(r['variance']) > 0.5: c['months'].append((MON[mi], round(r['variance'])))
        m_end = dt.date(2026, mi + 1, 1) + dt.timedelta(days=32); m_end = m_end.replace(day=1) - dt.timedelta(days=1)
        if r['unconfirmed'] > LOOK_MIN_UNC and (asof - m_end).days > LOOK_AGE_DAYS: c['unc'].append((MON[mi], round(r['unconfirmed']), (asof - m_end).days))
for client, c in byc.items():
    rule = arules['clients'].get(client)
    if (abs(c['variance']) >= LOOK_CUM and not rule) or (rule and c['variance'] < rule.get('min_neg', 0)):
        lookout.append(dict(kind='Cumulative variance above threshold', client=client, type=c['type'], amount=round(c['variance'], 2), tracked=round(c['tracked'], 2), invoiced=round(c['invoiced'], 2),
                            detail=('collected MORE than tracked' if c['variance'] > 0 else 'collected LESS than tracked') + ' - by month: ' + ', '.join(f"{m} {v:+,}" for m, v in c['months'])))
    if c['unc']:
        lookout.append(dict(kind='Tracked but not collected', client=client, type=c['type'], amount=round(sum(v for _, v, _ in c['unc']), 2), tracked=round(c['tracked'], 2), invoiced=round(c['invoiced'], 2),
                            detail='months ended more than %d days ago with no invoice: ' % LOOK_AGE_DAYS + ', '.join(f"{m} {v:,} ({d}d)" for m, v, d in c['unc'])))
lookout.sort(key=lambda x: (x['kind'], -abs(x['amount'])))
audit['lookout'] = lookout
vt = defaultdict(lambda: dict(n=0, net=0.0, vat=defaultdict(float), entity=set()))
for i in invoices:
    if i['cancelled'] or i.get('kind') == 'creditmemo': continue
    V = vt[i['client']]; V['n'] += 1; V['net'] += i['net_aed']; V['vat'][str(i['vat'])] += i['net_aed']; V['entity'].add(i['entity'])
audit['vat'] = sorted([dict(client=c, entity=', '.join(sorted(v['entity'])), lines=v['n'], net=round(v['net'], 2), treatment={k: round(x, 2) for k, x in v['vat'].items()}) for c, v in vt.items()], key=lambda r: -abs(r['net']))
audit['excluded'] = [dict(inv=i['inv'], client=i['client'], date=i['date'], desc=i['desc'], net_aed=i['net_aed'], reason='KSA non-performance income (software resale / project) - not performance revenue') for i in excluded_other]
data = dict(
    meta=dict(generated=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC'), as_of='2026-12-16', months=MON, scope='Jan-Nov 2026', currency='AED (VAT-exclusive)',
              invoices_used=len([i for i in invoices if not i['cancelled']]), source='QuickBooks Online (ITCAN UAE, Al Taathir UAE, Moontech) + Zoho Books (ITCAN KSA)', rules=__doc__.strip().split('Rules implemented')[1].strip()),
    d5=d5_months, income=income_months, variances=dict(months=var_months, rows=var_rows), bridge=bridge,
    pnl=dict(moontech=pnl_mt, itcan=pnl_it), mt_model=mt_model, mt_reco=mt_reco, prior_year=prior_year, flags=flags, pending=pending, audit=audit)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(data, open(OUT, 'w'), indent=0, ensure_ascii=False)
open(OUT.replace('data.json', 'data.js'), 'w').write('window.DATA=' + json.dumps(data, ensure_ascii=False) + ';')
ytd = lambda key: sum(mm['totals'][key] for mm in income_months)
print(f"D5 YTD {ytd('d5'):,.0f} | tracked {ytd('tracked'):,.0f} | unconfirmed {ytd('unconfirmed'):,.0f} | invoiced {ytd('invoiced'):,.0f} | variance {ytd('variance'):,.0f} (MT {ytd('variance_mt'):,.0f} / non-MT {ytd('variance_non_mt'):,.0f})")
print(f"plug YTD {sum(plug):,.0f} | Moontech sales {sum(p['sales'] for p in pnl_mt):,.0f} | ITCAN sales {sum(p['sales'] for p in pnl_it):,.0f} | MT model {sum(c['total'] for c in mt_model):,.0f}")
print(f"flags: {len(flags)}  prior-year lines: {len(prior_year)} ({sum(p['amount'] for p in prior_year):,.0f})")
