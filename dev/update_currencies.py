#!/usr/bin/env python3
"""
Refreshes the bundled NOWPayments currency data:

    NOWPAYMENTS_API_KEY=... python3 dev/update_currencies.py

Writes pretix_nowpayments/currencies.json (name, display ticker,
network and memo requirement per currency) and downloads the
matching logos to pretix_nowpayments/static/pretix_nowpayments/coins/.

The plugin ships this snapshot instead of asking the API at runtime, so the
pay page needs no extra API call and loads nothing from third parties. Run
it again when NOWPayments adds currencies you want to look right; unknown
tickers still work, they just get a plain page.
"""
import json
import os
import re
import requests
import sys
from pathlib import Path

API = 'https://api.nowpayments.io/v1/full-currencies'
LOGO_HOST = 'https://nowpayments.io'
ROOT = Path(__file__).resolve().parent.parent / 'pretix_nowpayments'
DATA = ROOT / 'currencies.json'
COINS = ROOT / 'static' / 'pretix_nowpayments' / 'coins'

# Anything that could make an SVG do more than draw
UNSAFE_SVG = re.compile(rb'<script|<foreignObject|\son\w+\s*=|javascript:|<!ENTITY', re.I)
EXTERNAL_REF = re.compile(rb'(?:href|src)\s*=\s*["\'](?!#|data:image/)', re.I)


def fetch_logo(session, code, logo_url):
    """Downloads one SVG logo; returns True if it was saved (or is there)."""
    target = COINS / '{}.svg'.format(code)
    if target.exists():
        return True
    if not logo_url or not logo_url.endswith('.svg'):
        return False
    resp = session.get(LOGO_HOST + logo_url, timeout=20)
    body = resp.content
    if resp.status_code != 200 or b'<svg' not in body[:2000]:
        return False
    if UNSAFE_SVG.search(body) or EXTERNAL_REF.search(body) or len(body) > 60_000:
        print('skipping logo for {} (unsafe or too large)'.format(code), file=sys.stderr)
        return False
    target.write_bytes(body)
    return True


def main():
    key = os.environ.get('NOWPAYMENTS_API_KEY')
    if not key:
        sys.exit('Set NOWPAYMENTS_API_KEY (any NOWPayments API key works).')
    session = requests.Session()
    resp = session.get(API, headers={'x-api-key': key}, timeout=30)
    resp.raise_for_status()

    COINS.mkdir(parents=True, exist_ok=True)
    result = {}
    for cur in sorted(resp.json()['currencies'], key=lambda c: c['code'].lower()):
        code = cur['code'].lower()
        if not re.fullmatch(r'[a-z0-9]+', code):
            continue
        # Deliberately not stored: "smart_contract" and "network_precision".
        # Both are wrong for some currencies (tokens listed without a
        # contract, TON with 8 decimals), and wallet links built on them
        # could send the wrong asset or amount.
        entry = {
            'name': cur['name'].strip(),
            'ticker': (cur.get('ticker') or code).lower(),
            'network': (cur.get('network') or '').lower(),
        }
        if cur.get('extra_id_exists'):
            entry['memo'] = True
        if fetch_logo(session, code, cur.get('logo_url')):
            entry['logo'] = True
        result[code] = entry

    DATA.write_text(json.dumps(result, indent=1, sort_keys=True, ensure_ascii=False) + '\n')
    print('{} currencies, {} with logo'.format(
        len(result), sum(1 for e in result.values() if e.get('logo'))))


if __name__ == '__main__':
    main()
