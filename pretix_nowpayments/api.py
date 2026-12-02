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
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import __version__

logger = logging.getLogger('pretix.plugins.nowpayments')

LIVE_URL = 'https://api.nowpayments.io/v1/'
SANDBOX_URL = 'https://api-sandbox.nowpayments.io/v1/'


class NowPaymentsError(Exception):
    pass


class NowPaymentsClient:
    """
    Minimal NOWPayments API client. All calls happen server-side so the
    customer never talks to NOWPayments directly.
    """

    def __init__(self, api_key: str, sandbox: bool = False,
                 timeout=(5, 10), retries: int = 2):
        self.base_url = SANDBOX_URL if sandbox else LIVE_URL
        # (connect, read) seconds. Calls happen inside customer-facing
        # requests, so a slow NOWPayments API must not tie up workers.
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers['x-api-key'] = api_key
        self.session.headers['User-Agent'] = 'pretix-nowpayments/{}'.format(__version__)
        # Retry transient failures at the transport level. Only GETs are
        # retried on 5xx responses: POST /payment is not idempotent and a
        # retry could leave an orphaned second payment behind.
        self.session.mount('https://', HTTPAdapter(max_retries=Retry(
            total=retries,
            backoff_factor=0.3,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=['GET'],
        )))

    def _request(self, method, path, **kwargs):
        try:
            resp = self.session.request(
                method, self.base_url + path, timeout=self.timeout, **kwargs
            )
        except requests.RequestException as e:
            logger.exception('NOWPayments API request failed: %s %s', method, path)
            raise NowPaymentsError(str(e)) from e
        if resp.status_code >= 400:
            logger.error('NOWPayments API error %s on %s %s: %s',
                         resp.status_code, method, path, resp.text[:500])
            try:
                message = resp.json().get('message', resp.text[:200])
            except ValueError:
                message = resp.text[:200]
            raise NowPaymentsError('HTTP {}: {}'.format(resp.status_code, message))
        try:
            data = resp.json()
        except ValueError as e:
            raise NowPaymentsError('Invalid JSON in API response') from e
        if not isinstance(data, dict):
            raise NowPaymentsError('Unexpected API response')
        return data

    def status(self):
        return self._request('GET', 'status')

    def currencies(self):
        """Returns the list of ticker strings enabled for this account."""
        return self._request('GET', 'merchant/coins').get('selectedCurrencies', [])

    def full_currencies(self):
        """Returns currency metadata (name, network, extra_id requirement, ...)."""
        return self._request('GET', 'full-currencies').get('currencies', [])

    def min_amount(self, currency_from, currency_to=None, fiat_equivalent=None):
        params = {'currency_from': currency_from}
        if currency_to:
            params['currency_to'] = currency_to
        if fiat_equivalent:
            params['fiat_equivalent'] = fiat_equivalent
        return self._request('GET', 'min-amount', params=params)

    def estimate(self, amount, currency_from, currency_to):
        return self._request('GET', 'estimate', params={
            'amount': str(amount),
            'currency_from': currency_from,
            'currency_to': currency_to,
        })

    def create_payment(self, price_amount, price_currency, pay_currency, *,
                       ipn_callback_url=None, order_id=None, order_description=None):
        body = {
            # the API expects a JSON number, not a string
            'price_amount': float(price_amount),
            'price_currency': price_currency,
            'pay_currency': pay_currency,
        }
        if ipn_callback_url:
            body['ipn_callback_url'] = ipn_callback_url
        if order_id:
            body['order_id'] = order_id
        if order_description:
            body['order_description'] = order_description
        return self._request('POST', 'payment', json=body)

    def payment_status(self, payment_id):
        return self._request('GET', 'payment/{}'.format(payment_id))

    def update_estimate(self, payment_id):
        """
        Refreshes the rate estimate of a pending payment. Returns the new
        pay_amount and expiration_estimate_date; calling before the current
        estimate expires returns it unchanged.
        """
        return self._request('POST', 'payment/{}/update-merchant-estimate'.format(payment_id))
