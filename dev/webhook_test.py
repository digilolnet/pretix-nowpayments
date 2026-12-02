# Simulates a signed NOWPayments IPN callback against the dev instance.
#
#   python3 dev/webhook_test.py <payment_status> [order_id] [--tamper]
#
# e.g. python3 dev/webhook_test.py confirmed NPTEST-P-1
import hashlib
import hmac
import json
import os
import sys
import urllib.request

IPN_SECRET = 'test-ipn-secret'
URL = os.environ.get('NP_WEBHOOK_URL',
                     'http://localhost:8346/digilol/conf/nowpayments/webhook/')

status = sys.argv[1] if len(sys.argv) > 1 else 'confirmed'
order_id = sys.argv[2] if len(sys.argv) > 2 else 'NPTEST-P-1'
tamper = '--tamper' in sys.argv

body = {
    'payment_id': int(os.environ.get('NP_PAYMENT_ID', 4945313)),
    'parent_payment_id': None,
    'invoice_id': None,
    'payment_status': status,
    'pay_address': '888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkRxbANsAnjyPbb3iQ1YBRk1UXcdRsiKc9dhwMVgN5S9cQUiyoogDavup3H',
    'payin_extra_id': None,
    'price_amount': 25.0,
    'price_currency': 'eur',
    'pay_amount': 0.17070286,
    'actually_paid': 0.1 if status == 'partially_paid' else 0.17070286,
    'actually_paid_at_fiat': 0,
    'pay_currency': 'xmr',
    'order_id': order_id,
    'order_description': 'Order NPTEST for Test Conf',
    'purchase_id': '5837122',
    'outcome_amount': 0.169,
    'outcome_currency': 'xmr',
    'payment_extra_ids': None,
    'fee': {'currency': 'xmr', 'depositFee': 0.0002, 'serviceFee': 0.0008, 'withdrawalFee': 0},
}

raw = json.dumps(body).encode()
# NOWPayments signs the payload with recursively sorted keys
sorted_str = json.dumps(body, sort_keys=True, separators=(',', ':'))
sig = hmac.new(IPN_SECRET.encode(), sorted_str.encode(), hashlib.sha512).hexdigest()
if tamper:
    sig = '0' * len(sig)

req = urllib.request.Request(URL, data=raw, method='POST', headers={
    'Content-Type': 'application/json',
    'x-nowpayments-sig': sig,
})
try:
    with urllib.request.urlopen(req) as resp:
        print('HTTP', resp.status)
except urllib.error.HTTPError as e:
    print('HTTP', e.code)
