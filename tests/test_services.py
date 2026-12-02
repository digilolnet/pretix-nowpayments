# NOWPayments plugin for Pretix.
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

import pytest
from datetime import timedelta
from django.utils.timezone import now
from pretix.base.models import OrderPayment

from pretix_nowpayments.api import NowPaymentsClient, NowPaymentsError
from pretix_nowpayments.services import poll_payment, refresh_estimate_if_needed
from pretix_nowpayments.signals import poll_pending_payments


@pytest.fixture
def api(mocker):
    """The NOWPayments client with every network method mocked."""
    return mocker.patch.multiple(
        NowPaymentsClient,
        payment_status=mocker.DEFAULT, update_estimate=mocker.DEFAULT,
    )


def _expire_estimate(payment, seconds_ago=10):
    info = payment.info_data
    info['expiration_estimate_date'] = (now() - timedelta(seconds=seconds_ago)).isoformat()
    payment.info_data = info
    payment.save()


@pytest.mark.django_db
def test_poll_confirms_payment(payment, api):
    api['payment_status'].return_value = {'payment_id': 4945313, 'payment_status': 'finished'}
    assert poll_payment(payment, 60) is True
    api['payment_status'].assert_called_once_with('4945313')
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED


@pytest.mark.django_db
def test_poll_is_throttled(payment, api):
    api['payment_status'].return_value = {'payment_status': 'waiting'}
    assert poll_payment(payment, 60) is True
    assert poll_payment(payment, 60) is False
    assert poll_payment(payment, 0) is True
    assert api['payment_status'].call_count == 2


@pytest.mark.django_db
def test_failed_poll_is_throttled_and_harmless(payment, api):
    api['payment_status'].side_effect = NowPaymentsError('boom')
    assert poll_payment(payment, 60) is False
    assert poll_payment(payment, 60) is False
    assert api['payment_status'].call_count == 1
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CREATED


@pytest.mark.django_db
def test_poll_without_payment_id(payment, api):
    payment.info_data = {}
    payment.save()
    assert poll_payment(payment, 0) is False
    api['payment_status'].assert_not_called()


@pytest.mark.django_db
def test_estimate_is_refreshed_after_expiry(payment, api):
    _expire_estimate(payment)
    new_expiry = (now() + timedelta(minutes=20)).isoformat()
    api['update_estimate'].return_value = {
        'pay_amount': 1.5e-05, 'expiration_estimate_date': new_expiry}

    assert refresh_estimate_if_needed(payment) is True
    payment.refresh_from_db()
    assert payment.info_data['pay_amount'] == '0.000015'
    assert payment.info_data['expiration_estimate_date'] == new_expiry
    # the new estimate is still valid, nothing to do
    assert refresh_estimate_if_needed(payment) is False
    assert api['update_estimate'].call_count == 1


@pytest.mark.django_db
def test_estimate_not_refreshed_while_valid_or_paid(payment, api):
    assert refresh_estimate_if_needed(payment) is False  # no expiry known

    _expire_estimate(payment, seconds_ago=-600)
    assert refresh_estimate_if_needed(payment) is False  # still valid

    _expire_estimate(payment)
    info = payment.info_data
    info['callback'] = {'payment_status': 'confirming'}
    payment.info_data = info
    payment.save()
    assert refresh_estimate_if_needed(payment) is False  # funds on the way

    api['update_estimate'].assert_not_called()


@pytest.mark.django_db
def test_failed_estimate_refresh_keeps_amount(payment, api):
    _expire_estimate(payment)
    api['update_estimate'].side_effect = NowPaymentsError('boom')
    assert refresh_estimate_if_needed(payment) is False
    assert refresh_estimate_if_needed(payment) is False  # throttled
    assert api['update_estimate'].call_count == 1
    payment.refresh_from_db()
    assert payment.info_data['pay_amount'] == '0.17070286'


@pytest.mark.django_db
def test_periodic_task_polls_only_older_pending_payments(payment, api):
    api['payment_status'].return_value = {'payment_status': 'expired'}

    poll_pending_payments(sender=None)  # too fresh, the pay page handles it
    api['payment_status'].assert_not_called()

    OrderPayment.objects.filter(pk=payment.pk).update(created=now() - timedelta(hours=1))
    poll_pending_payments(sender=None)
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_FAILED

    poll_pending_payments(sender=None)  # no longer pending
    assert api['payment_status'].call_count == 1
