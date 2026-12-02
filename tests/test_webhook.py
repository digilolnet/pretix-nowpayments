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

import json
import pytest
from pretix.base.models import Order, OrderPayment

from pretix_nowpayments.services import LOG_ACTION

from .conftest import callback_body


@pytest.mark.django_db
def test_confirmed_callback_marks_order_paid(payment, send_callback):
    assert send_callback('confirmed').status_code == 200

    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED
    assert payment.order.status == Order.STATUS_PAID
    info = payment.info_data
    assert info['callback']['payment_status'] == 'confirmed'
    # data from payment creation survives
    assert info['pay_address'] and info['payment_id'] == '4945313'
    assert payment.order.all_logentries().filter(action_type=LOG_ACTION).count() == 1


@pytest.mark.django_db
def test_callbacks_are_idempotent(payment, send_callback):
    for _ in range(3):
        assert send_callback('finished').status_code == 200
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED
    assert payment.order.all_logentries().filter(action_type=LOG_ACTION).count() == 1


@pytest.mark.django_db
def test_confirm_on_finished_setting(event, payment, send_callback):
    event.settings.payment_nowpayments_confirm_on = 'finished'

    send_callback('confirmed')
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CREATED

    send_callback('finished')
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED


@pytest.mark.django_db
@pytest.mark.parametrize('status', ['waiting', 'confirming', 'partially_paid'])
def test_in_progress_statuses_keep_payment_open(payment, send_callback, status):
    assert send_callback(status).status_code == 200
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CREATED
    assert payment.info_data['callback']['payment_status'] == status


@pytest.mark.django_db
@pytest.mark.parametrize('status', ['failed', 'expired'])
def test_failure_statuses_fail_payment_and_keep_info(payment, send_callback, status):
    assert send_callback(status).status_code == 200
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_FAILED
    assert payment.order.status == Order.STATUS_PENDING
    assert payment.info_data['payment_id'] == '4945313'
    assert payment.info_data['callback']['payment_status'] == status


@pytest.mark.django_db
def test_stale_callback_does_not_regress_status(payment, send_callback):
    send_callback('finished')
    assert send_callback('confirming').status_code == 200
    payment.refresh_from_db()
    assert payment.info_data['callback']['payment_status'] == 'finished'
    assert payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED


@pytest.mark.django_db
def test_late_funds_confirm_a_failed_payment(payment, send_callback):
    payment.fail()
    send_callback('finished')
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED


@pytest.mark.django_db
def test_sold_out_sets_quota_flag(payment, item, send_callback):
    item.quotas.update(size=0)
    order = payment.order
    order.status = Order.STATUS_EXPIRED
    order.save()

    assert send_callback('finished').status_code == 200
    payment.refresh_from_db()
    order.refresh_from_db()
    assert payment.info_data['quota_exceeded'] is True
    assert order.status == Order.STATUS_EXPIRED


@pytest.mark.django_db
def test_signature_with_unicode_and_exponent_numbers(payment, send_callback):
    raw = json.dumps(callback_body('confirmed', order_description='Order für Köln – ✓'),
                     ensure_ascii=False).replace('0.0002', '2e-7')
    assert '2e-7' in raw
    assert send_callback(raw=raw).status_code == 200
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED


@pytest.mark.django_db
@pytest.mark.parametrize('kwargs', [
    {'signature': '0' * 128},
    {'secret': 'wrong-secret'},
    {'raw': 'not json'},
    {'raw': '[1, 2]'},
])
def test_invalid_callbacks_are_rejected(payment, send_callback, kwargs):
    assert send_callback('confirmed', **kwargs).status_code == 400
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CREATED


@pytest.mark.django_db
def test_missing_signature_header(payment, client):
    r = client.post('/digilol/conf/nowpayments/webhook/', data='{}',
                    content_type='application/json')
    assert r.status_code == 400


@pytest.mark.django_db
def test_no_ipn_secret_configured(event, payment, send_callback):
    event.settings.payment_nowpayments_ipn = ''
    assert send_callback('confirmed').status_code == 500
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CREATED


@pytest.mark.django_db
def test_unknown_order_is_acknowledged(payment, send_callback):
    assert send_callback('confirmed', order_id='NOPE-P-1').status_code == 200
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CREATED


@pytest.mark.django_db
def test_foreign_payment_id_is_rejected(payment, send_callback):
    assert send_callback('confirmed', payment_id=999).status_code == 400
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CREATED


@pytest.mark.django_db
def test_redeposit_matches_via_parent_payment_id(payment, send_callback):
    assert send_callback('finished', payment_id=999,
                         parent_payment_id=4945313).status_code == 200
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED


@pytest.mark.django_db
def test_legacy_bare_order_code(payment, send_callback):
    assert send_callback('finished', order_id='NPTEST').status_code == 200
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED


@pytest.mark.django_db
def test_get_is_not_allowed(payment, client):
    assert client.get('/digilol/conf/nowpayments/webhook/').status_code == 405
