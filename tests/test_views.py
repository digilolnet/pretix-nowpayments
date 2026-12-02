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
import re
from datetime import timedelta
from django.utils.timezone import now
from pretix.base.models import OrderPayment

from pretix_nowpayments.api import NowPaymentsClient
from pretix_nowpayments.currencies import display_ticker
from pretix_nowpayments.views import COIN_LOGOS


@pytest.fixture
def urls(payment):
    args = '{}/{}/{}/'.format(payment.order.code, payment.order.secret, payment.local_id)
    return {
        'pay': '/digilol/conf/nowpayments/pay/' + args,
        'status': '/digilol/conf/nowpayments/status/' + args,
        'order': '/digilol/conf/order/{}/{}/'.format(payment.order.code, payment.order.secret),
    }


@pytest.fixture
def api(mocker):
    return mocker.patch.object(NowPaymentsClient, 'payment_status',
                               return_value={'payment_status': 'waiting'})


def _update_info(payment, **changes):
    info = payment.info_data
    info.update(changes)
    payment.info_data = info
    payment.save()


def test_coin_logos_are_bundled():
    assert {'xmr', 'btc', 'usdt'} <= COIN_LOGOS


@pytest.mark.django_db
def test_pay_page_shows_payment_details(client, payment, urls):
    r = client.get(urls['pay'])
    content = r.content.decode()
    assert r.status_code == 200
    assert 'no-store' in r.headers['Cache-Control']
    assert 'Pay with Monero' in content
    assert '0.17070286' in content
    assert 'monero:888tNkZr' in content
    assert 'coins/xmr' in content
    assert content.count('<svg') >= 2  # URI and address-only QR codes
    assert urls['status'] in content
    # leaving the pay page mid-payment would be bad: external links open a new tab
    assert 'fd-tos.pdf" target="_blank" rel="noopener"' in content


@pytest.mark.django_db
def test_pay_page_memo_currency(client, payment, urls):
    _update_info(payment, pay_currency='xrp', pay_address='rEb8TK3gBgk5auZkwc6sHnwrGVJH8DuaLh',
                 payin_extra_id='355812842', pay_amount='48.5')
    content = client.get(urls['pay']).content.decode()
    assert 'Destination tag' in content
    assert '355812842' in content
    assert 'cannot be detected' in content


@pytest.mark.django_db
def test_pay_page_partial_payment(client, payment, urls):
    _update_info(payment, callback={'payment_status': 'partially_paid', 'actually_paid': 0.07})
    content = client.get(urls['pay']).content.decode()
    assert 'id="partial-notice"' in content
    # only the rest is asked for: shown, and encoded in the wallet link
    assert 'data-quoted="0.17070286">0.10070286<' in content
    assert 'tx_amount=0.10070286' in content


@pytest.mark.django_db
def test_pay_page_sold_out_notice_even_when_confirmed(client, payment, urls):
    _update_info(payment, quota_exceeded=True, callback={'payment_status': 'finished'})
    payment.state = OrderPayment.PAYMENT_STATE_CONFIRMED
    payment.save()
    r = client.get(urls['pay'])
    assert r.status_code == 200
    content = r.content.decode()
    assert 'sold out' in content
    assert 'support@example.com' in content


@pytest.mark.django_db
@pytest.mark.parametrize('state,suffix', [
    (OrderPayment.PAYMENT_STATE_CONFIRMED, '?paid=yes'),
    (OrderPayment.PAYMENT_STATE_FAILED, ''),
    (OrderPayment.PAYMENT_STATE_CANCELED, ''),
])
def test_pay_page_redirects_when_done(client, payment, urls, state, suffix):
    payment.state = state
    payment.save()
    r = client.get(urls['pay'])
    assert r.status_code == 302
    assert r.headers['Location'].endswith(urls['order'] + suffix)


@pytest.mark.django_db
@pytest.mark.parametrize('view', ['pay', 'status'])
def test_wrong_secret_is_not_found(client, payment, urls, view):
    url = urls[view].replace(payment.order.secret, 'x' * 16)
    assert client.get(url).status_code == 404


@pytest.mark.django_db
def test_other_providers_payments_are_not_exposed(client, payment, urls):
    payment.provider = 'banktransfer'
    payment.save()
    assert client.get(urls['pay']).status_code == 404


@pytest.mark.django_db
def test_status_polls_api_and_reports_progress(client, payment, urls, api):
    api.return_value = {'payment_status': 'confirming', 'actually_paid': 0.17070286}
    data = client.get(urls['status']).json()
    assert data == {
        'status': 'confirming', 'step': 2, 'paid': False, 'redirect': None,
        'actually_paid': 0.17070286,
        'pay_amount': '0.17070286', 'rate_remaining': None, 'quota_exceeded': False,
    }
    # second request within the throttle window does not hit the API again
    client.get(urls['status'])
    assert api.call_count == 1


@pytest.mark.django_db
def test_status_redirects_once_paid(client, payment, urls, api):
    api.return_value = {'payment_status': 'finished'}
    data = client.get(urls['status']).json()
    assert data['redirect'].endswith(urls['order'] + '?paid=yes')
    assert data['paid'] is True
    payment.refresh_from_db()
    assert payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED


@pytest.mark.django_db
def test_status_does_not_poll_finished_payments(client, payment, urls, api):
    payment.state = OrderPayment.PAYMENT_STATE_CONFIRMED
    payment.save()
    client.get(urls['status'])
    api.assert_not_called()


@pytest.mark.django_db
def test_pay_page_shows_rate_countdown(client, payment, urls):
    _update_info(payment, expiration_estimate_date=(now() + timedelta(minutes=10)).isoformat())
    content = client.get(urls['pay']).content.decode()
    assert 'id="rate-count" data-remaining="59' in content


@pytest.mark.django_db
def test_pay_page_tells_orders_without_email_to_bookmark(client, payment, urls):
    assert 'Bookmark this page' not in client.get(urls['pay']).content.decode()
    payment.order.email = None
    payment.order.save()
    assert 'Bookmark this page' in client.get(urls['pay']).content.decode()


@pytest.mark.django_db
def test_address_is_grouped_but_copies_cleanly(client, payment, urls):
    content = client.get(urls['pay']).content.decode()
    # groups of four, digits marked so they can be colored differently
    assert '<span><b>888</b>t</span><span>NkZr</span>' in content
    # no whitespace between groups, so copying the element gives the address
    address = re.search(r'id="address"[^>]*>(.*?)</p>', content, re.S).group(1)
    assert re.sub(r'</?(span|b)>', '', address) == payment.info_data['pay_address']


@pytest.mark.django_db
@pytest.mark.parametrize('status,title', [
    ('confirming', 'Payment seen, waiting for the network to confirm it'),
    ('confirmed', 'Payment confirmed, finishing up'),
])
def test_pay_page_hides_payment_details_once_funds_are_seen(client, event, payment, urls,
                                                            status, title):
    # 'finished' keeps the payment open so the in-between states can be shown
    event.settings.payment_nowpayments_confirm_on = 'finished'
    _update_info(payment, callback={'payment_status': status, 'actually_paid': 0.17070286})
    content = client.get(urls['pay']).content.decode()
    assert 'We have your payment' in content
    assert 'do not send it again' in content
    assert title in content
    # nothing that invites a second payment
    assert 'id="address"' not in content
    assert 'monero:' not in content
    assert '<svg' not in content


@pytest.mark.django_db
@pytest.mark.parametrize('color,on', [('#3b1c4a', '#ffffff'), ('#ffd400', '#000000')])
def test_pay_page_uses_shop_color_with_readable_text(client, event, payment, urls, color, on):
    event.settings.primary_color = color
    content = client.get(urls['pay']).content.decode()
    assert 'data-accent="{}" data-on-accent="{}"'.format(color, on) in content


@pytest.mark.django_db
def test_pay_page_ignores_malformed_shop_color(client, event, payment, urls):
    event.settings.primary_color = 'red;} body{display:none'
    assert 'data-accent' not in client.get(urls['pay']).content.decode()


@pytest.mark.django_db
def test_pay_page_script_loads_in_head(client, payment, urls):
    # the shop color must apply before the first paint
    head = client.get(urls['pay']).content.decode().split('</head>')[0]
    assert 'pay.' in head and '<script src=' in head


@pytest.mark.django_db
@pytest.mark.parametrize('currency,network,shown', [
    ('xmr', 'xmr', None),            # a coin on its own chain has no network to pick
    ('btc', 'btc', None),
    ('usdttrc20', 'trx', 'Tron'),    # tokens do: the wrong one loses the money
    ('ethbase', 'base', 'Base'),
    ('xmr', None, None),
])
def test_network_is_only_named_when_it_differs_from_the_coin(client, payment, urls,
                                                             currency, network, shown):
    _update_info(payment, pay_currency=currency, network=network)
    content = client.get(urls['pay']).content.decode()
    assert ('class="network"' in content) is bool(shown)
    if shown:
        assert shown + ' network' in content
        assert 'To this {} address'.format(display_ticker(currency)) in content


def test_qr_svg_draws_exactly_the_dark_modules():
    import qrcode

    from pretix_nowpayments.views import _qr_svg

    svg = _qr_svg('monero:888tNkZr?tx_amount=0.5')
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=2)
    qr.add_data('monero:888tNkZr?tx_amount=0.5')
    qr.make(fit=True)
    matrix = qr.get_matrix()

    drawn = set()
    for x, y, length in re.findall(r'M(\d+) (\d+)\.5h(\d+)', svg):
        drawn.update((int(x) + i, int(y)) for i in range(int(length)))
    expected = {(x, y) for y, row in enumerate(matrix) for x, dark in enumerate(row) if dark}
    assert drawn == expected
    assert 'viewBox="0 0 {0} {0}"'.format(len(matrix)) in svg
