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
from datetime import timedelta
from decimal import Decimal
from django.utils.timezone import now
from django_scopes import scopes_disabled
from pretix.base.models import Event, Item, Order, OrderPosition, Organizer, Quota

from pretix_nowpayments import ipn

IPN_SECRET = 'test-ipn-secret'
XMR_ADDRESS = ('888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkRxbANsAnjyPbb3iQ1YBRk1UXcd'
               'RsiKc9dhwMVgN5S9cQUiyoogDavup3H')


@pytest.fixture(autouse=True)
def _no_scopes():
    # Webhooks and periodic tasks run without an organizer scope; the
    # tests access models the same way.
    with scopes_disabled():
        yield


@pytest.fixture
def event(db):
    organizer = Organizer.objects.create(name='Digilol', slug='digilol')
    event = Event.objects.create(
        organizer=organizer, name='Test Conf', slug='conf', currency='EUR',
        date_from=now() + timedelta(days=30), live=True,
        plugins='pretix_nowpayments',
    )
    event.settings.payment_nowpayments__enabled = True
    event.settings.payment_nowpayments_endpoint = 'sandbox'
    event.settings.payment_nowpayments_api_key = 'dummy-api-key'
    event.settings.payment_nowpayments_ipn = IPN_SECRET
    event.settings.payment_nowpayments_currencies = 'xmr,btc,xrp'
    event.settings.payment_nowpayments_email = 'support@example.com'
    return event


@pytest.fixture
def item(event):
    item = Item.objects.create(event=event, name='Ticket', default_price=Decimal('25.00'))
    quota = Quota.objects.create(event=event, name='Tickets', size=10)
    quota.items.add(item)
    return item


@pytest.fixture
def order(event, item):
    order = Order.objects.create(
        code='NPTEST', event=event, email='buyer@example.com',
        status=Order.STATUS_PENDING, datetime=now(),
        expires=now() + timedelta(days=10), total=Decimal('25.00'),
        sales_channel=event.organizer.sales_channels.get(identifier='web'),
    )
    OrderPosition.objects.create(order=order, item=item, variation=None,
                                 price=Decimal('25.00'))
    return order


@pytest.fixture
def payment(order):
    payment = order.payments.create(provider='nowpayments', amount=order.total,
                                    state='created')
    payment.info_data = {
        'payment_id': '4945313',
        'pay_address': XMR_ADDRESS,
        'pay_amount': '0.17070286',
        'pay_currency': 'xmr',
        'payin_extra_id': None,
        'network': 'xmr',
    }
    payment.save()
    return payment


@pytest.fixture
def provider(event):
    return event.get_payment_providers()['nowpayments']


def callback_body(status, **overrides):
    body = {
        'payment_id': 4945313,
        'parent_payment_id': None,
        'payment_status': status,
        'pay_address': XMR_ADDRESS,
        'price_amount': 25,
        'price_currency': 'eur',
        'pay_amount': 0.17070286,
        'actually_paid': 0.17070286,
        'pay_currency': 'xmr',
        'order_id': 'NPTEST-P-1',
        'order_description': 'Order NPTEST for Test Conf',
        'outcome_amount': 0.169,
        'outcome_currency': 'xmr',
        'fee': {'currency': 'xmr', 'depositFee': 0.0002, 'serviceFee': 0.0008},
    }
    body.update(overrides)
    return body


@pytest.fixture
def send_callback(client):
    """Posts a correctly signed IPN callback and returns the response."""
    def send(status='confirmed', *, secret=IPN_SECRET, signature=None, raw=None,
             **overrides):
        raw = raw if raw is not None else json.dumps(callback_body(status, **overrides))
        if signature is None:
            try:
                signature = ipn.signature(secret, raw)
            except ValueError:
                signature = 'ab' * 64
        return client.post(
            '/digilol/conf/nowpayments/webhook/', data=raw,
            content_type='application/json',
            headers={'x-nowpayments-sig': signature},
        )
    return send
