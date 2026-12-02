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
"""
Payment state handling shared by the IPN webhook, the pay page and the
periodic poll. Everything that mutates ``OrderPayment.info`` lives here and
does so under a row lock, since callbacks and polls can arrive concurrently.

Layout of ``OrderPayment.info_data``:

- ``payment_id``, ``pay_address``, ``pay_amount``, ``pay_currency``,
  ``payin_extra_id``, ``network``, ``expiration_estimate_date``, ...:
  what NOWPayments returned when the payment was created.
- ``callback``: the latest status object from NOWPayments (IPN body or
  ``GET /payment/{id}`` response).
- ``quota_exceeded``: funds arrived but the order could not be marked paid.
- ``last_poll``, ``last_estimate_refresh``: unix timestamps for throttling.
"""

import logging
import time
from contextlib import contextmanager
from django.db import transaction
from django.utils.dateparse import parse_datetime
from django.utils.timezone import now
from pretix.base.models import OrderPayment, Quota
from pretix.helpers import OF_SELF

from .api import NowPaymentsError
from .currencies import plain_amount

logger = logging.getLogger('pretix.plugins.nowpayments')

LOG_ACTION = 'pretix.plugins.nowpayments.event'

# Which NOWPayments statuses mark the pretix payment as paid, depending on
# the organizer's "confirm_on" setting.
PAID_STATUSES = {
    'confirmed': {'confirmed', 'sending', 'finished'},
    'finished': {'finished'},
}
FAILED_STATUSES = {'failed', 'expired'}

# Progress of a payment through the NOWPayments lifecycle. Updates can
# arrive out of order (IPN retries, a poll racing a callback); one that
# would move the stored status backwards is stale and gets ignored.
_STATUS_RANK = {
    'waiting': 0,
    'confirming': 1,
    'partially_paid': 1,
    'confirmed': 2,
    'sending': 3,
    'finished': 4,
    'failed': 5,
    'expired': 5,
    'refunded': 5,
}

# Minimum seconds between GET /v1/payment/{id} calls per payment when the
# customer's browser polls our status endpoint.
POLL_INTERVAL_PAY_PAGE = 60
# Minimum seconds between polls from the periodic task.
POLL_INTERVAL_PERIODIC = 600
# Minimum seconds between attempts to refresh an expired rate estimate.
ESTIMATE_REFRESH_INTERVAL = 60


@contextmanager
def _locked(payment: OrderPayment):
    """
    Yields ``(locked_payment, info)`` inside a transaction holding a row
    lock; ``info`` is written back on exit and mirrored onto ``payment``.
    """
    with transaction.atomic():
        locked = OrderPayment.objects.select_for_update(of=OF_SELF).get(pk=payment.pk)
        info = locked.info_data
        yield locked, info
        locked.info_data = info
        locked.save(update_fields=['info'])
    payment.info = locked.info


def _claim(payment: OrderPayment, key: str, min_interval: int) -> bool:
    """
    Throttle: returns True (and records the attempt) if ``key`` was last
    claimed more than ``min_interval`` seconds ago. Recording before the
    API call means failing calls are throttled too.
    """
    now_ts = int(time.time())
    with _locked(payment) as (_p, info):
        if now_ts - info.get(key, 0) < min_interval:
            return False
        info[key] = now_ts
    return True


def payment_status(payment: OrderPayment) -> str:
    """Latest status reported by NOWPayments ('waiting' before any update)."""
    return payment.info_data.get('callback', {}).get('payment_status') or 'waiting'


def apply_update(payment: OrderPayment, data: dict) -> OrderPayment:
    """
    Applies a payment status object coming from either an IPN callback or a
    status poll: stores it, logs status changes and confirms or fails the
    pretix payment as needed. Safe to call repeatedly with the same data.
    """
    status = data.get('payment_status')
    confirm_on = payment.payment_provider.settings.get('confirm_on', 'confirmed')
    paid_statuses = PAID_STATUSES.get(confirm_on, PAID_STATUSES['confirmed'])

    with _locked(payment) as (locked, info):
        old_status = info.get('callback', {}).get('payment_status')
        if _STATUS_RANK.get(status, 0) < _STATUS_RANK.get(old_status, 0):
            logger.info('Ignoring stale status %s for %s (already %s)',
                        status, locked.full_id, old_status)
            return payment
        info['callback'] = data
        changed = status != old_status
        # confirm()/fail() below copy ``info`` to the database themselves
        locked.info_data = info
        if changed:
            locked.order.log_action(LOG_ACTION, data=data)

        if status in paid_statuses:
            # Also confirm payments the customer abandoned or that failed
            # in the meantime: the money has arrived either way.
            if locked.state not in (OrderPayment.PAYMENT_STATE_CONFIRMED,
                                    OrderPayment.PAYMENT_STATE_REFUNDED):
                try:
                    locked.confirm()
                except Quota.QuotaExceededException:
                    info['quota_exceeded'] = True
                    logger.error('Payment %s received but no tickets left.', locked.full_id)
        elif status in FAILED_STATUSES and changed:
            if locked.state in (OrderPayment.PAYMENT_STATE_CREATED,
                                OrderPayment.PAYMENT_STATE_PENDING):
                locked.info_data = info
                locked.save(update_fields=['info'])
                locked.fail(log_data={'payment_status': status})

    payment.refresh_from_db()
    return payment


def poll_payment(payment: OrderPayment, min_interval: int) -> bool:
    """
    Fallback for missed IPN callbacks: fetches the payment status from the
    NOWPayments API, at most once per ``min_interval`` seconds per payment.
    Returns whether a poll actually happened.
    """
    payment_id = payment.info_data.get('payment_id')
    if not payment_id or not _claim(payment, 'last_poll', min_interval):
        return False

    try:
        data = payment.payment_provider.client.payment_status(payment_id)
    except NowPaymentsError as e:
        logger.warning('Failed to poll payment %s: %s', payment.full_id, e)
        return False

    apply_update(payment, data)
    return True


def estimate_expiry(payment: OrderPayment):
    """Parsed expiration_estimate_date, or None."""
    raw = payment.info_data.get('expiration_estimate_date')
    return parse_datetime(raw) if raw else None


def refresh_estimate_if_needed(payment: OrderPayment) -> bool:
    """
    Floating-rate quotes (pay_amount) are only valid until
    expiration_estimate_date; once that passes and the customer still
    hasn't paid, fetch a fresh estimate so the page shows an amount that
    will actually settle the full price. Returns True if it changed.
    """
    payment_id = payment.info_data.get('payment_id')
    if not payment_id or payment_status(payment) != 'waiting':
        return False
    expires = estimate_expiry(payment)
    if not expires or expires > now():
        return False
    if not _claim(payment, 'last_estimate_refresh', ESTIMATE_REFRESH_INTERVAL):
        return False

    try:
        data = payment.payment_provider.client.update_estimate(payment_id)
    except NowPaymentsError as e:
        logger.warning('Failed to refresh estimate for %s: %s', payment.full_id, e)
        return False
    if not data.get('pay_amount'):
        return False

    with _locked(payment) as (_p, info):
        info['pay_amount'] = plain_amount(data['pay_amount'])
        info['expiration_estimate_date'] = data.get('expiration_estimate_date')
    return True
