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

import logging
from datetime import timedelta
from django.dispatch import receiver
from django.utils.timezone import now
from django.utils.translation import gettext_lazy as _
from django_scopes import scopes_disabled
from pretix.base.logentrytypes import OrderLogEntryType, log_entry_types
from pretix.base.models import OrderPayment
from pretix.base.signals import periodic_task, register_payment_providers

from .services import LOG_ACTION, POLL_INTERVAL_PERIODIC, poll_payment

logger = logging.getLogger('pretix.plugins.nowpayments')

# Upper bound of NOWPayments API calls per periodic run
MAX_POLLS_PER_RUN = 50


@receiver(register_payment_providers, dispatch_uid="payment_nowpayments")
def register_payment_provider(sender, **kwargs):
    from .payment import NowPayments

    return NowPayments


@receiver(signal=periodic_task, dispatch_uid="nowpayments_periodic_poll")
@scopes_disabled()
def poll_pending_payments(sender, **kwargs):
    """
    Safety net for missed IPN callbacks (pretix downtime, NOWPayments retry
    window exhausted, expired payments which never get callbacks): poll the
    status of pending NOWPayments payments, throttled per payment.
    """
    payments = OrderPayment.objects.filter(
        provider='nowpayments',
        state__in=(OrderPayment.PAYMENT_STATE_CREATED,
                   OrderPayment.PAYMENT_STATE_PENDING),
        # NOWPayments expires payments after 7 days; keep a day of slack
        created__gt=now() - timedelta(days=8),
        created__lt=now() - timedelta(minutes=5),
    ).select_related('order', 'order__event').order_by('pk')

    polled = 0
    for payment in payments.iterator(chunk_size=200):
        try:
            polled += poll_payment(payment, POLL_INTERVAL_PERIODIC)
        except Exception:
            # One broken payment/event must not break the whole cron run
            logger.exception('Periodic poll failed for %s', payment.full_id)
        if polled >= MAX_POLLS_PER_RUN:
            break


@log_entry_types.new()
class NowPaymentsStatusLogEntryType(OrderLogEntryType):
    action_type = LOG_ACTION

    STATUS_TEXTS = {
        'waiting': _('Waiting for the customer to send the funds.'),
        'confirming': _('Transaction found, waiting for blockchain confirmations.'),
        'confirmed': _('Transaction confirmed on the blockchain.'),
        'sending': _('Funds are being sent to your payout wallet.'),
        'partially_paid': _('The customer sent less than the required amount.'),
        'finished': _('Payment finished.'),
        'failed': _('Payment failed.'),
        'refunded': _('Payment refunded.'),
        'expired': _('Payment expired before the customer paid.'),
    }

    def display(self, logentry, data):
        status = data.get('payment_status')
        return _('NOWPayments reported a payment status: {}').format(
            self.STATUS_TEXTS.get(status, status))
