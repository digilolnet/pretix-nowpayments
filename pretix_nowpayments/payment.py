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
import re
from collections import OrderedDict
from decimal import Decimal
from django import forms
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.template.loader import get_template
from django.utils.translation import gettext_lazy as _
from functools import cached_property
from pretix.base.forms import SecretKeySettingsField
from pretix.base.models import Event, OrderPayment
from pretix.base.payment import BasePaymentProvider, PaymentException
from pretix.base.settings import SettingsSandbox
from pretix.multidomain.urlreverse import build_absolute_uri, eventreverse

from .api import NowPaymentsClient, NowPaymentsError
from .currencies import (
    approx_amount,
    currency_name,
    display_ticker,
    memo_label,
    plain_amount,
)

logger = logging.getLogger('pretix.plugins.nowpayments')

DEFAULT_CURRENCIES = 'xmr,btc'
TICKER_RE = re.compile(r'^[a-z0-9]+$')


def parse_tickers(raw):
    return [t.strip().lower() for t in (raw or '').split(',') if t.strip()]


class NowPayments(BasePaymentProvider):
    identifier = 'nowpayments'
    verbose_name = 'NOWPayments'
    public_name = _('Cryptocurrency')
    abort_pending_allowed = True

    def __init__(self, event: Event):
        super().__init__(event)
        self.settings = SettingsSandbox('payment', 'nowpayments', event)

    @property
    def test_mode_message(self):
        if self.settings.get('endpoint') == 'sandbox':
            return _('The NOWPayments sandbox API is being used, no money will actually be '
                     'transferred.')
        return None

    @property
    def settings_form_fields(self):
        d = OrderedDict(list(super().settings_form_fields.items()) + [
            ('endpoint', forms.ChoiceField(
                label=_('Endpoint'),
                initial='live',
                choices=(
                    ('live', _('Use production API to accept money')),
                    ('sandbox', _('Use sandbox API to test')),
                ))),
            ('api_key', SecretKeySettingsField(label=_('API key'))),
            ('ipn', SecretKeySettingsField(
                label=_('IPN secret key'),
                help_text=_('Generated in the NOWPayments dashboard under Settings → Payments. '
                            'Required, payments are only marked as paid via signed IPN '
                            'callbacks.'))),
            ('currencies', forms.CharField(
                label=_('Accepted cryptocurrencies'),
                initial=DEFAULT_CURRENCIES,
                help_text=_('Comma-separated list of NOWPayments currency tickers, e.g. '
                            '"xmr,btc,ltc,usdttrc20". Each currency must also be enabled in '
                            'your NOWPayments dashboard coin settings.'))),
            ('confirm_on', forms.ChoiceField(
                label=_('Mark order as paid on status'),
                initial='confirmed',
                choices=(
                    ('confirmed', _('"confirmed" – customer\'s transaction has enough blockchain '
                                    'confirmations (faster for the customer)')),
                    ('finished', _('"finished" – funds have settled in your NOWPayments balance '
                                   '(recommended by NOWPayments)')),
                ))),
            ('email', forms.EmailField(
                label=_('Contact e-mail'),
                required=False,
                help_text=_('Shown to customers if something requires manual intervention, e.g. '
                            'their payment arrived after tickets sold out.'))),
        ])
        return d

    def settings_form_clean(self, cleaned_data):
        cleaned_data = super().settings_form_clean(cleaned_data)
        key = 'payment_nowpayments_currencies'
        if cleaned_data.get(key):
            tickers = parse_tickers(cleaned_data[key])
            invalid = [t for t in tickers if not TICKER_RE.match(t)]
            if invalid:
                raise ValidationError({key: _('Invalid currency ticker: {}').format(
                    ', '.join(invalid))})
            cleaned_data[key] = ','.join(dict.fromkeys(tickers))
        return cleaned_data

    @cached_property
    def client(self) -> NowPaymentsClient:
        return NowPaymentsClient(
            self.settings.get('api_key', ''),
            sandbox=self.settings.get('endpoint') == 'sandbox',
        )

    @property
    def _configured_currencies(self):
        return (parse_tickers(self.settings.get('currencies'))
                or parse_tickers(DEFAULT_CURRENCIES))

    @property
    def payment_form_fields(self):
        return OrderedDict([
            ('currency', forms.ChoiceField(
                label=_('Pay with'),
                choices=[(t, currency_name(t)) for t in self._configured_currencies],
            )),
        ])

    def _available_currencies(self):
        """
        Currencies currently enabled on the NOWPayments account, cached
        briefly so checkout doesn't hit the API on every request.
        """
        key = 'pretix_nowpayments_coins_{}_{}'.format(
            self.event.pk, self.settings.get('endpoint', 'live'))
        coins = cache.get(key)
        if coins is None:
            coins = [c.lower() for c in self.client.currencies()]
            cache.set(key, coins, 300)
        return coins

    def _check_availability(self, request, total, currency):
        if currency not in self._configured_currencies:
            messages.error(request, _('Please select a currency to pay with.'))
            return False

        try:
            if currency not in self._available_currencies():
                messages.error(request, _('The selected currency is currently unavailable, '
                                          'please choose a different one.'))
                return False
            min_amount = self.client.min_amount(currency)
            estimate = self.client.estimate(total, self.event.currency.lower(), currency)
            estimated = Decimal(str(estimate['estimated_amount']))
            minimum = Decimal(str(min_amount['min_amount']))
        except (NowPaymentsError, KeyError, ArithmeticError) as e:
            logger.warning('NOWPayments availability check failed: %r', e)
            messages.error(request, _('Failed to contact NOWPayments, please try again '
                                      'later.'))
            return False

        if minimum > estimated:
            messages.error(request, _('This order total is below the minimum amount NOWPayments '
                                      'accepts for the selected currency. Please choose a '
                                      'different currency.'))
            return False

        # an estimate: a few significant digits, not false precision
        request.session['payment_nowpayments_estimate'] = approx_amount(estimated)
        return True

    def checkout_prepare(self, request, cart):
        if not super().checkout_prepare(request, cart):
            return False
        currency = request.session.get('payment_nowpayments_currency')
        return self._check_availability(request, cart['total'], currency)

    def payment_prepare(self, request, payment):
        if not super().payment_prepare(request, payment):
            return False
        currency = request.session.get('payment_nowpayments_currency')
        return self._check_availability(request, payment.amount, currency)

    def payment_is_valid_session(self, request):
        return bool(request.session.get('payment_nowpayments_currency'))

    def checkout_confirm_render(self, request, order=None, info_data=None):
        template = get_template('pretix_nowpayments/checkout_payment_confirm.html')
        ctx = {
            'request': request,
            'event': self.event,
            'currency_name': currency_name(
                request.session.get('payment_nowpayments_currency', '')),
            'currency': display_ticker(
                request.session.get('payment_nowpayments_currency', '')),
            'estimate': request.session.get('payment_nowpayments_estimate'),
        }
        return template.render(ctx)

    def execute_payment(self, request, payment: OrderPayment):
        currency = request.session.get('payment_nowpayments_currency')
        if not currency:
            raise PaymentException(_('Your session expired, please select the payment method '
                                     'again.'))

        callback_url = build_absolute_uri(self.event, 'plugins:pretix_nowpayments:webhook')
        order_desc = 'Order {} for {}'.format(payment.order.code, str(self.event.name))

        try:
            created = self.client.create_payment(
                payment.amount, self.event.currency.lower(), currency,
                ipn_callback_url=callback_url,
                # full_id (CODE-P-x) lets the webhook find this exact payment
                order_id=payment.full_id,
                order_description=order_desc,
            )
        except NowPaymentsError as e:
            raise PaymentException(
                _('Failed to create the payment on NOWPayments, please try again.')) from e

        if not created.get('pay_address') or not created.get('pay_amount'):
            logger.error('NOWPayments create_payment returned unexpected data: %s', created)
            raise PaymentException(_('NOWPayments returned an invalid response, please try '
                                     'again.'))

        payment.info_data = {
            'payment_id': str(created.get('payment_id')),
            'pay_address': created['pay_address'],
            'pay_amount': plain_amount(created['pay_amount']),
            'pay_currency': currency,
            'payin_extra_id': created.get('payin_extra_id'),
            'network': created.get('network'),
            'purchase_id': created.get('purchase_id'),
            'created_at': created.get('created_at'),
            'valid_until': created.get('valid_until'),
            'expiration_estimate_date': created.get('expiration_estimate_date'),
        }
        payment.save(update_fields=['info'])

        return eventreverse(self.event, 'plugins:pretix_nowpayments:pay', kwargs={
            'order': payment.order.code,
            'secret': payment.order.secret,
            'payment': payment.local_id,
        })

    def payment_pending_render(self, request, payment: OrderPayment) -> str:
        template = get_template('pretix_nowpayments/pending.html')
        info = payment.info_data
        ctx = {
            'payment_info': info,
            'payment': payment,
            'currency': display_ticker(info.get('pay_currency') or ''),
            'extra_label': memo_label(info.get('pay_currency') or ''),
            'pay_url': eventreverse(self.event, 'plugins:pretix_nowpayments:pay', kwargs={
                'order': payment.order.code,
                'secret': payment.order.secret,
                'payment': payment.local_id,
            }),
        }
        return template.render(ctx)

    def payment_control_render(self, request, payment: OrderPayment) -> str:
        template = get_template('pretix_nowpayments/control.html')
        info = payment.info_data
        ctx = {
            'payment_info': info,
            'callback': info.get('callback', {}),
            'payment': payment,
        }
        return template.render(ctx)

    def payment_control_render_short(self, payment: OrderPayment) -> str:
        info = payment.info_data
        return '{} {}'.format(
            (info.get('pay_currency') or '').upper(), info.get('payment_id', ''))

    def matching_id(self, payment: OrderPayment):
        return payment.info_data.get('payment_id')

    def api_payment_details(self, payment: OrderPayment):
        info = payment.info_data
        return {
            'payment_id': info.get('payment_id'),
            'pay_currency': info.get('pay_currency'),
            'pay_amount': info.get('pay_amount'),
            'pay_address': info.get('pay_address'),
            'payment_status': info.get('callback', {}).get('payment_status'),
        }

    def shred_payment_info(self, obj):
        if not obj.info:
            return
        d = obj.info_data
        for k in ('pay_address', 'payin_extra_id'):
            d.pop(k, None)
        d['_shredded'] = True
        obj.info_data = d
        obj.save(update_fields=['info'])
