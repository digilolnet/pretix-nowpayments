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
import responses

from pretix_nowpayments.api import (
    LIVE_URL,
    SANDBOX_URL,
    NowPaymentsClient,
    NowPaymentsError,
)


@pytest.fixture
def client():
    return NowPaymentsClient('key', sandbox=True, retries=0)


def test_base_url():
    assert NowPaymentsClient('k').base_url == LIVE_URL
    assert NowPaymentsClient('k', sandbox=True).base_url == SANDBOX_URL


@responses.activate
def test_create_payment(client):
    responses.post(SANDBOX_URL + 'payment', json={'payment_id': '1', 'pay_address': 'a'})
    result = client.create_payment(
        '25.00', 'eur', 'xmr', ipn_callback_url='https://x/webhook/', order_id='A-P-1')

    assert result['payment_id'] == '1'
    request = responses.calls[0].request
    assert request.headers['x-api-key'] == 'key'
    assert json.loads(request.body) == {
        'price_amount': 25.0, 'price_currency': 'eur', 'pay_currency': 'xmr',
        'ipn_callback_url': 'https://x/webhook/', 'order_id': 'A-P-1',
    }


@responses.activate
def test_currencies(client):
    responses.get(SANDBOX_URL + 'merchant/coins', json={'selectedCurrencies': ['XMR', 'BTC']})
    assert client.currencies() == ['XMR', 'BTC']


@responses.activate
def test_estimate_passes_parameters(client):
    responses.get(SANDBOX_URL + 'estimate', json={'estimated_amount': 0.17})
    client.estimate('25.00', 'eur', 'xmr')
    assert responses.calls[0].request.params == {
        'amount': '25.00', 'currency_from': 'eur', 'currency_to': 'xmr'}


@responses.activate
def test_error_response_raises_with_api_message(client):
    responses.get(SANDBOX_URL + 'payment/1', status=403, json={'message': 'Invalid api key'})
    with pytest.raises(NowPaymentsError, match='HTTP 403: Invalid api key'):
        client.payment_status(1)


@responses.activate
def test_non_json_response_raises(client):
    responses.get(SANDBOX_URL + 'status', body='<html>maintenance</html>')
    with pytest.raises(NowPaymentsError):
        client.status()


@responses.activate
def test_connection_error_raises(client):
    # no response registered -> ConnectionError
    with pytest.raises(NowPaymentsError):
        client.status()
