# NOWPayments plugin for Pretix.
# Copyright (C) 2023 İrem Kuyucu <irem@digilol.net>
# Copyright (C) 2026 Laurynas Četyrkinas <laurynas@digilol.net>
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as
# published by the Free Software Foundation, either version 3 of the
# License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

import hmac
import json
import logging
import qrcode
import re
from decimal import Decimal, InvalidOperation
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils.html import escape, format_html_join
from django.utils.safestring import mark_safe
from django.utils.timezone import now
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_safe
from django_scopes import scopes_disabled
from pathlib import Path
from pretix.base.models import Order, OrderPayment
from pretix.multidomain.urlreverse import eventreverse

from . import ipn
from .currencies import (
    base_ticker,
    currency_name,
    display_ticker,
    foreign_network,
    memo_label,
    payment_uri,
    plain_amount,
)
from .services import (
    POLL_INTERVAL_PAY_PAGE,
    apply_update,
    estimate_expiry,
    payment_status,
    poll_payment,
    refresh_estimate_if_needed,
)

logger = logging.getLogger('pretix.plugins.nowpayments')

# order_id we send to NOWPayments is OrderPayment.full_id, e.g. "A1B2C-P-1".
# Plugin versions before 2.0 sent the bare order code.
ORDER_ID_RE = re.compile(r'^([A-Z0-9]+)-P-(\d+)$')

# What the customer reads for each NOWPayments status: a headline and one
# line that says what happens next and whether they need to do anything.
# Unexplained, open-ended waits are the stressful ones, so every state
# answers "is it working?" and "what do I do now?".
STATUS_TEXTS = {
    'waiting': (
        _('Waiting for your payment'),
        _('This page updates by itself as soon as your payment is seen.'),
    ),
    'partially_paid': (
        _('Part of the payment has arrived'),
        _('Send the remaining amount to the same address to complete your order.'),
    ),
    'confirming': (
        _('Payment seen, waiting for the network to confirm it'),
        _('Nothing more to do. This usually takes a few minutes; you can '
          'leave this page and come back with the same link.'),
    ),
    'confirmed': (
        _('Payment confirmed, finishing up'),
        _('Nothing more to do. Your order will be ready in a moment.'),
    ),
    'sending': (
        _('Payment confirmed, finishing up'),
        _('Nothing more to do. Your order will be ready in a moment.'),
    ),
    'finished': (
        _('Payment complete'),
        _('Taking you to your order.'),
    ),
    'failed': (_('Payment failed'), ''),
    'expired': (_('Payment expired'), ''),
}

# Progress shown as three steps: 1 send, 2 seen on the network, 3 confirmed.
STATUS_STEPS = {
    'waiting': 1, 'partially_paid': 1,
    'confirming': 2,
    'confirmed': 3, 'sending': 3, 'finished': 3,
}

HEX_COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')

# Tickers we ship a logo for (static/pretix_nowpayments/coins/<ticker>.svg)
COIN_LOGOS = frozenset(
    p.stem for p in
    (Path(__file__).parent / 'static' / 'pretix_nowpayments' / 'coins').glob('*.svg')
)


def _find_payment(event, order_id):
    qs = OrderPayment.objects.filter(order__event=event, provider='nowpayments')
    m = ORDER_ID_RE.match(order_id or '')
    if m:
        return qs.filter(order__code=m.group(1), local_id=int(m.group(2))).first()
    # Legacy payments created with the bare order code
    return qs.filter(order__code=order_id).last()


@csrf_exempt
@require_POST
@scopes_disabled()
def webhook(request, *args, **kwargs):
    header_sig = request.headers.get('x-nowpayments-sig')
    if not header_sig:
        logger.warning('x-nowpayments-sig header is missing in callback.')
        return HttpResponse(status=400)

    ipn_secret = request.event.settings.payment_nowpayments_ipn
    if not ipn_secret:
        logger.error('Received callback but no IPN secret is configured.')
        return HttpResponse(status=500)

    try:
        body = request.body.decode('utf-8')
    except UnicodeDecodeError:
        return HttpResponse(status=400)
    if not ipn.verify(ipn_secret, body, header_sig):
        logger.warning("Callback signature is invalid.")
        return HttpResponse(status=400)

    data = json.loads(body)
    if not isinstance(data, dict):
        return HttpResponse(status=400)

    payment = _find_payment(request.event, str(data.get('order_id') or ''))
    if payment is None:
        logger.warning('Verified callback matches no payment, order_id=%s',
                       data.get('order_id'))
        # 200 so NOWPayments stops retrying; nothing to do on our side
        return HttpResponse(status=200)

    # Make sure the callback is about the payment we created (re-deposits
    # for the same purchase carry our id in parent_payment_id instead).
    known_id = payment.info_data.get('payment_id')
    callback_ids = {str(data.get('payment_id')), str(data.get('parent_payment_id'))}
    if known_id and str(known_id) not in callback_ids:
        logger.warning('Callback payment_id %s does not match stored id %s for %s',
                       data.get('payment_id'), known_id, payment.full_id)
        return HttpResponse(status=400)

    apply_update(payment, data)
    return HttpResponse(status=200)


def _resolve_payment(request, order, secret, payment):
    try:
        o = Order.objects.get(code=order, event=request.event)
    except Order.DoesNotExist:
        raise Http404()
    if not hmac.compare_digest(o.secret.encode(), secret.encode()):
        raise Http404()
    try:
        return o.payments.get(local_id=payment, provider='nowpayments')
    except OrderPayment.DoesNotExist:
        raise Http404()


def _quota_exceeded(info):
    # "QuotaExceeded" was written by plugin versions before 2.0
    return bool(info.get('quota_exceeded') or info.get('QuotaExceeded'))


def _redirect_url(payment):
    """
    Where to send the customer once there is nothing left to do on the pay
    page, or None while the payment is still in progress.
    """
    if _quota_exceeded(payment.info_data):
        # Paid but no ticket: keep them on the pay page, which explains it
        return None
    order_url = eventreverse(payment.order.event, 'presale:event.order', kwargs={
        'order': payment.order.code,
        'secret': payment.order.secret,
    })
    if payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED:
        return order_url + '?paid=yes'
    if payment.state in (OrderPayment.PAYMENT_STATE_FAILED,
                         OrderPayment.PAYMENT_STATE_CANCELED,
                         OrderPayment.PAYMENT_STATE_REFUNDED):
        return order_url
    return None


def _address_html(value, size=4):
    """
    The address as markup that is easier to compare by eye, in two ways:

    - split into short groups. People verify long strings by glancing at the
      start and end only, which is exactly what address swapping malware
      counts on; groups make the whole string comparable against the
      wallet's display, a few characters at a time.
    - digits in a different color than letters, so look-alikes such as
      0/O and 1/l are told apart.

    There is no whitespace between the groups (the gaps are CSS), so the
    element's text is still the plain address when selected or copied.
    """
    value = str(value)
    return format_html_join('', '<span>{}</span>', (
        (mark_safe(re.sub(r'(\d+)', r'<b>\1</b>', escape(value[i:i + size]))),)
        for i in range(0, len(value), size)
    ))


def _accent(event):
    """
    The shop's own brand color and a readable text color on top of it, so
    the pay page visibly belongs to the shop the customer just came from.
    """
    color = event.settings.primary_color or ''
    if not HEX_COLOR_RE.match(color):
        return None

    def channel(i):
        c = int(color[i:i + 2], 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    # WCAG relative luminance; pick whichever of black/white contrasts more
    luminance = 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5)
    return {'color': color, 'on': '#000000' if luminance > 0.179 else '#ffffff'}


def _rate_remaining(payment):
    """Whole seconds until the rate estimate expires, or None."""
    expires = estimate_expiry(payment)
    if not expires:
        return None
    return max(0, int((expires - now()).total_seconds()))


def _remaining_amount(amount, actually_paid):
    try:
        remaining = Decimal(str(amount)) - Decimal(str(actually_paid))
    except InvalidOperation:
        return None
    return plain_amount(remaining) if remaining > 0 else None


def _qr_svg(data, with_logo=False):
    """
    The QR code as inline SVG. It is part of the page rather than a separate
    image so that it needs no extra request, no JavaScript and no second URL
    that exposes the payment details.

    Drawn as one path of horizontal strokes, one per run of dark modules,
    in whole module units. That is a fraction of the size of an SVG with a
    square per module, which matters because the QR codes are most of the
    page.
    """
    qr = qrcode.QRCode(
        # a center logo obscures modules; H (30%) redundancy absorbs that
        error_correction=(qrcode.constants.ERROR_CORRECT_H if with_logo
                          else qrcode.constants.ERROR_CORRECT_M),
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    matrix = qr.get_matrix()  # rows of booleans, quiet zone included

    strokes = []
    for y, row in enumerate(matrix):
        x = 0
        while x < len(row):
            if not row[x]:
                x += 1
                continue
            start = x
            while x < len(row) and row[x]:
                x += 1
            strokes.append('M{} {}.5h{}'.format(start, y, x - start))
    # built from integers only, nothing here comes from user input
    return mark_safe(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        'shape-rendering="crispEdges"><path stroke="#000" d="{d}"/></svg>'.format(
            size=len(matrix), d=''.join(strokes))
    )


def _coin_logo(currency):
    """
    Static path of the coin logo, trying the exact ticker first and then
    the base coin without a network suffix (usdttrc20 -> usdt).
    """
    for ticker in (currency.lower(), base_ticker(currency)):
        if ticker in COIN_LOGOS:
            return 'pretix_nowpayments/coins/{}.svg'.format(ticker)
    return None


def _qr_codes(uri, address, extra_id, extra_label, with_logo):
    qrs = []
    if uri != address:
        # Some wallets don't parse URI parameters; offer an address-only QR
        # as an alternative when the URI carries more than the address.
        qrs.append({'key': 'uri', 'label': _('With amount'),
                    'svg': _qr_svg(uri, with_logo)})
        qrs.append({'key': 'addr', 'label': _('Address only'),
                    'svg': _qr_svg(address, with_logo)})
    else:
        qrs.append({'key': 'addr', 'label': _('Address'),
                    'svg': _qr_svg(address, with_logo)})
    if extra_id:
        qrs.append({'key': 'extra', 'label': extra_label,
                    'svg': _qr_svg(str(extra_id), with_logo)})
    return qrs


@never_cache
@require_safe
def pay(request, *args, order=None, secret=None, payment=None, **kwargs):
    p = _resolve_payment(request, order, secret, payment)
    refresh_estimate_if_needed(p)

    redirect_url = _redirect_url(p)
    if redirect_url:
        return redirect(redirect_url)

    info = p.info_data
    address = info.get('pay_address')
    amount = info.get('pay_amount')
    currency = info.get('pay_currency', '')
    if not address or not amount:
        raise Http404()

    status = payment_status(p)
    actually_paid = info.get('callback', {}).get('actually_paid') or 0
    extra_id = info.get('payin_extra_id')
    extra_label = memo_label(currency)
    network = foreign_network(currency, info.get('network'))
    coin_logo = _coin_logo(currency)
    # After a partial payment only the rest is due: that is the amount to
    # show, copy and encode in the QR code.
    remaining = (_remaining_amount(amount, actually_paid)
                 if status == 'partially_paid' and actually_paid else None)
    uri = payment_uri(
        currency, address, remaining or amount,
        label=str(request.event.name),
        description='Order {} for {}'.format(p.order.code, request.event.name),
        extra_id=extra_id,
    )

    return render(request, 'pretix_nowpayments/pay.html', {
        'event': request.event,
        'order': p.order,
        'payment': p,
        'address': address,
        'address_html': _address_html(address),
        'extra_id_html': _address_html(extra_id, size=64) if extra_id else '',
        'amount': remaining or amount,
        'quoted_amount': amount,
        'currency': display_ticker(currency),
        'currency_name': currency_name(currency),
        'extra_id': extra_id,
        'extra_label': extra_label,
        'network': network,
        # next to a network badge the ticker reads better than the full
        # name: "USDT address [Tron network]"
        'address_coin': display_ticker(currency) if network else currency_name(currency),
        'qrs': _qr_codes(uri, address, extra_id, extra_label, bool(coin_logo)),
        'wallet_uri': uri if uri != address else None,
        'coin_logo': coin_logo,
        'status': status,
        'step': STATUS_STEPS.get(status, 1),
        'status_title': STATUS_TEXTS.get(status, (status, ''))[0],
        'status_detail': STATUS_TEXTS.get(status, (status, ''))[1],
        'status_texts': {k: [str(t), str(d)] for k, (t, d) in STATUS_TEXTS.items()},
        'accent': _accent(request.event),
        'actually_paid': actually_paid,
        'remaining': remaining,
        'rate_remaining': _rate_remaining(p),
        'quota_exceeded': _quota_exceeded(info),
        'contact_email': (request.event.settings.payment_nowpayments_email or
                          request.event.settings.contact_mail),
        'fiat_amount': p.amount,
        'fiat_currency': request.event.currency,
        'status_url': eventreverse(request.event, 'plugins:pretix_nowpayments:status', kwargs={
            'order': p.order.code,
            'secret': p.order.secret,
            'payment': p.local_id,
        }),
    })


@never_cache
@require_safe
def status(request, *args, order=None, secret=None, payment=None, **kwargs):
    p = _resolve_payment(request, order, secret, payment)
    # Fallback for missed IPN callbacks: while the customer is watching the
    # pay page, ask the NOWPayments API directly — at most once a minute.
    if p.state in (OrderPayment.PAYMENT_STATE_CREATED,
                   OrderPayment.PAYMENT_STATE_PENDING):
        poll_payment(p, POLL_INTERVAL_PAY_PAGE)
        refresh_estimate_if_needed(p)
    st = payment_status(p)
    info = p.info_data
    return JsonResponse({
        'status': st,
        'step': STATUS_STEPS.get(st, 1),
        'paid': p.state == OrderPayment.PAYMENT_STATE_CONFIRMED,
        'redirect': _redirect_url(p),
        'actually_paid': info.get('callback', {}).get('actually_paid') or 0,
        'pay_amount': info.get('pay_amount'),
        'rate_remaining': _rate_remaining(p) if st == 'waiting' else None,
        'quota_exceeded': _quota_exceeded(info),
    })
