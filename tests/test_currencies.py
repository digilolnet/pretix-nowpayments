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
from decimal import Decimal

from pretix_nowpayments.currencies import (
    _SNAPSHOT,
    approx_amount,
    base_ticker,
    currency_name,
    display_ticker,
    foreign_network,
    memo_label,
    payment_uri,
    plain_amount,
)


def test_currency_name():
    assert currency_name('XMR') == 'Monero'
    assert currency_name('usdttrc20') == 'Tether USD (Tron)'
    assert currency_name('xrp') == 'XRP'            # our override
    assert currency_name('dot') == 'Polkadot'       # not in the NOWPayments list
    assert currency_name('newcoin') == 'NEWCOIN'


@pytest.mark.parametrize('ticker,base', [
    ('usdttrc20', 'usdt'), ('usdcsol', 'usdc'), ('bnbmainnet', 'bnb'), ('ethbase', 'eth'),
    ('bnbbsc', 'bnb'), ('xmr', 'xmr'), ('sol', 'sol'),
])
def test_base_ticker(ticker, base):
    assert base_ticker(ticker) == base
    assert display_ticker(ticker) == base.upper()


@pytest.mark.parametrize('value,expected', [
    (1e-05, '0.00001'), (0.17070286, '0.17070286'), ('48.5', '48.5'),
    (Decimal('1E-8'), '0.00000001'), (3, '3'),
])
def test_plain_amount(value, expected):
    assert plain_amount(value) == expected


def test_payment_uri_monero():
    assert payment_uri('xmr', '88abc', '0.5', label='My Conf', description='Order A') == (
        'monero:88abc?tx_amount=0.5&recipient_name=My%20Conf&tx_description=Order%20A')


def test_payment_uri_bitcoin():
    assert payment_uri('btc', 'bc1q', '0.001') == 'bitcoin:bc1q?amount=0.001'


def test_payment_uri_does_not_duplicate_scheme():
    assert payment_uri('bch', 'bitcoincash:qq1', '1') == 'bitcoincash:qq1?amount=1'


def test_payment_uri_nano_uses_raw_units():
    assert payment_uri('xno', 'nano_1', '1.5') == (
        'nano:nano_1?amount=1500000000000000000000000000000')


@pytest.mark.parametrize('ticker', ['usdttrc20', 'xrp', 'xlm', 'unknown'])
def test_payment_uri_falls_back_to_address(ticker):
    assert payment_uri(ticker, 'ADDR', '1', extra_id='123') == 'ADDR'


@pytest.mark.parametrize('value,expected', [
    ('458.92425923', '458.9'), ('0.07165941', '0.07166'), ('0.00045327', '0.0004533'),
    ('1250000', '1250000'), ('92.651437', '92.65'), ('0', '0'), ('3', '3'),
])
def test_approx_amount(value, expected):
    assert approx_amount(value) == expected


@pytest.mark.parametrize('ticker,network,expected', [
    ('xmr', 'xmr', None), ('btc', None, None), ('eth', 'eth', None),
    ('usdttrc20', 'trx', 'Tron'), ('usdttrc20', None, 'Tron'),
    ('ethbase', 'base', 'Base'), ('usdcsol', 'sol', 'Solana'),
    ('newcoin', 'somechain', 'SOMECHAIN'), ('newcoin', None, None),
])
def test_foreign_network(ticker, network, expected):
    assert foreign_network(ticker, network) == expected


def test_memo_label():
    assert str(memo_label('xrp')) == 'Destination tag'
    assert str(memo_label('xlm')) == 'Memo'
    assert str(memo_label('unknown')) == 'Memo'


@pytest.mark.parametrize('ticker,amount,expected', [
    ('eth', '0.01612361', 'ethereum:0xAb?value=16123610000000000'),
    ('ethbase', '0.5', 'ethereum:0xAb@8453?value=500000000000000000'),
    ('bnbbsc', '1', 'ethereum:0xAb@56?value=1000000000000000000'),
    ('ton', '1.5', 'ton://transfer/0xAb?amount=1500000000'),
    ('algo', '2.25', 'algorand://0xAb?amount=2250000'),
    ('kas', '10', 'kaspa:0xAb?amount=10'),
    ('dgb', '10', 'digibyte:0xAb?amount=10'),
])
def test_payment_uri_native_coins(ticker, amount, expected):
    assert payment_uri(ticker, '0xAb', amount) == expected


@pytest.mark.parametrize('ticker', ['usdterc20', 'usdcsol', 'usdtton', 'usdcbase', 'pepe', 'pyusd'])
def test_tokens_never_get_a_wallet_link(ticker):
    # a wallet ignoring the token part would send the chain's own coin
    assert payment_uri(ticker, 'ADDR', '25') == 'ADDR'


def test_snapshot_is_well_formed():
    assert len(_SNAPSHOT) > 300
    for code, entry in _SNAPSHOT.items():
        assert code == code.lower() and code.isalnum()
        assert entry['name'] and entry['ticker']
        assert set(entry) <= {'name', 'ticker', 'network', 'memo', 'logo'}


def test_every_snapshot_logo_is_bundled():
    from pretix_nowpayments.views import COIN_LOGOS
    assert {c for c, e in _SNAPSHOT.items() if e.get('logo')} <= COIN_LOGOS
