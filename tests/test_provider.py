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
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.signed_cookies import SessionStore
from django.core.exceptions import ValidationError
from django.test import RequestFactory
from pretix.base.forms import SecretKeySettingsField
from pretix.base.models import LogEntry
from pretix.base.payment import PaymentException

from pretix_nowpayments.api import NowPaymentsClient, NowPaymentsError
from pretix_nowpayments.services import LOG_ACTION


@pytest.fixture
def api(mocker):
    mocks = {
        'currencies': mocker.Mock(return_value=['XMR', 'BTC']),
        'min_amount': mocker.Mock(return_value={'min_amount': 0.001}),
        'estimate': mocker.Mock(return_value={'estimated_amount': 0.17}),
        'create_payment': mocker.Mock(),
    }
    mocker.patch.multiple(NowPaymentsClient, **mocks)
    return mocks


@pytest.fixture
def request_(event):
    request = RequestFactory().get('/')
    request.event = event
    request.session = SessionStore()
    request._messages = FallbackStorage(request)
    return request


def _messages(request):
    return [str(m) for m in request._messages]


def test_provider_is_registered(provider):
    assert provider.identifier == 'nowpayments'
    assert provider.is_enabled
    assert provider.test_mode_message  # sandbox endpoint configured


def test_secrets_use_masked_fields(provider):
    fields = provider.settings_form_fields
    assert isinstance(fields['api_key'], SecretKeySettingsField)
    assert isinstance(fields['ipn'], SecretKeySettingsField)


def test_currency_list_is_normalized(provider):
    cleaned = provider.settings_form_clean(
        {'payment_nowpayments_currencies': ' XMR, btc ,,xmr,UsdtTrc20 '})
    assert cleaned['payment_nowpayments_currencies'] == 'xmr,btc,usdttrc20'


def test_invalid_currency_ticker_is_rejected(provider):
    with pytest.raises(ValidationError):
        provider.settings_form_clean({'payment_nowpayments_currencies': 'xmr,b t/c'})


def test_payment_form_offers_configured_currencies(provider):
    assert provider.payment_form_fields['currency'].choices == [
        ('xmr', 'Monero'), ('btc', 'Bitcoin'), ('xrp', 'XRP')]


def test_availability_ok_stores_estimate(provider, request_, api):
    assert provider._check_availability(request_, '25.00', 'xmr') is True
    assert request_.session['payment_nowpayments_estimate'] == '0.17'
    api['estimate'].assert_called_once_with('25.00', 'eur', 'xmr')


def test_confirm_step_names_coin_and_rounded_estimate(provider, request_, api):
    api['estimate'].return_value = {'estimated_amount': 458.92425923}
    request_.session['payment_nowpayments_currency'] = 'doge'
    event_currencies = provider.settings.get('currencies')
    provider.settings.set('currencies', event_currencies + ',doge')
    api['currencies'].return_value = ['DOGE']
    assert provider._check_availability(request_, '25.00', 'doge') is True
    html = provider.checkout_confirm_render(request_)
    assert 'You pay with Dogecoin, about 458.9 DOGE.' in html


@pytest.mark.parametrize('currency', [None, 'doge'])
def test_availability_rejects_unconfigured_currency(provider, request_, api, currency):
    assert provider._check_availability(request_, '25.00', currency) is False
    api['estimate'].assert_not_called()


def test_availability_rejects_currency_disabled_at_nowpayments(provider, request_, api):
    assert provider._check_availability(request_, '25.00', 'xrp') is False
    assert 'unavailable' in _messages(request_)[0]


def test_availability_rejects_amount_below_minimum(provider, request_, api):
    api['min_amount'].return_value = {'min_amount': 0.5}
    assert provider._check_availability(request_, '25.00', 'xmr') is False
    assert 'minimum' in _messages(request_)[0]


def test_availability_api_failure_does_not_leak_details(provider, request_, api):
    api['estimate'].side_effect = NowPaymentsError('HTTP 403: Invalid api key')
    assert provider._check_availability(request_, '25.00', 'xmr') is False
    assert 'api key' not in _messages(request_)[0]


@pytest.mark.django_db
def test_execute_payment_creates_payment_and_redirects(provider, request_, payment, api):
    payment.info_data = {}
    payment.save()
    request_.session['payment_nowpayments_currency'] = 'xmr'
    api['create_payment'].return_value = {
        'payment_id': 777, 'pay_address': '88abc', 'pay_amount': 1.5e-05,
        'network': 'xmr', 'expiration_estimate_date': '2030-01-01T00:00:00.000Z',
    }

    url = provider.execute_payment(request_, payment)

    assert url.endswith('/nowpayments/pay/NPTEST/{}/1/'.format(payment.order.secret))
    args, kwargs = api['create_payment'].call_args
    assert args == (payment.amount, 'eur', 'xmr')
    assert kwargs['order_id'] == 'NPTEST-P-1'
    assert kwargs['ipn_callback_url'].endswith('/digilol/conf/nowpayments/webhook/')
    payment.refresh_from_db()
    assert payment.info_data['payment_id'] == '777'
    assert payment.info_data['pay_amount'] == '0.000015'
    assert payment.info_data['pay_currency'] == 'xmr'


@pytest.mark.django_db
def test_execute_payment_api_error(provider, request_, payment, api):
    request_.session['payment_nowpayments_currency'] = 'xmr'
    api['create_payment'].side_effect = NowPaymentsError('boom')
    with pytest.raises(PaymentException):
        provider.execute_payment(request_, payment)


@pytest.mark.django_db
def test_execute_payment_without_session(provider, request_, payment, api):
    with pytest.raises(PaymentException):
        provider.execute_payment(request_, payment)
    api['create_payment'].assert_not_called()


@pytest.mark.django_db
def test_renderers(provider, request_, payment):
    info = payment.info_data
    info['callback'] = {'payment_status': 'confirming', 'actually_paid': 0.1}
    payment.info_data = info
    payment.save()

    assert '0.17070286' in provider.payment_pending_render(request_, payment)
    control = provider.payment_control_render(request_, payment)
    assert '4945313' in control and 'confirming' in control
    assert provider.payment_control_render_short(payment) == 'XMR 4945313'
    assert provider.matching_id(payment) == '4945313'
    assert provider.api_payment_details(payment)['payment_status'] == 'confirming'


@pytest.mark.django_db
def test_shredder_removes_addresses(provider, payment):
    provider.shred_payment_info(payment)
    payment.refresh_from_db()
    assert 'pay_address' not in payment.info_data
    assert payment.info_data['payment_id'] == '4945313'


@pytest.mark.django_db
def test_log_entry_is_human_readable(payment):
    payment.order.log_action(LOG_ACTION, data={'payment_status': 'confirming'})
    entry = LogEntry.objects.get(action_type=LOG_ACTION)
    assert 'waiting for blockchain confirmations' in str(entry.display())
