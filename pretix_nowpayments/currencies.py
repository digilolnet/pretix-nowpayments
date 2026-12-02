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

"""
What the plugin knows about each NOWPayments currency: its name, the ticker
a wallet shows, its network, whether it needs a memo, and how to build a
wallet link for it.

Names, tickers, networks and memo requirements come from a snapshot of the
NOWPayments currency list (currencies.json, refreshed with
dev/update_currencies.py). Tickers missing from it still work everywhere;
they are shown by their upper-cased ticker.
"""

import json
import re
from decimal import Decimal
from django.utils.translation import gettext_lazy as _
from pathlib import Path
from urllib.parse import quote, urlencode

_SNAPSHOT = json.loads(
    (Path(__file__).parent / 'currencies.json').read_text(encoding='utf-8'))

# Names we prefer over the ones in the snapshot.
_NAME_OVERRIDES = {
    'xrp': 'XRP',
    'ton': 'Toncoin',
    'bnbbsc': 'BNB',
    'maticmainnet': 'Polygon (POL)',
}

# Currencies NOWPayments accepts but does not list in its currency metadata.
_UNLISTED_NAMES = {
    'dot': 'Polkadot',
    'bnbmainnet': 'BNB',
    'near': 'NEAR',
    'nano': 'Nano',
    'xno': 'Nano',
    'firo': 'Firo',
    'beam': 'Beam',
    'tusd': 'TrueUSD',
    'usdtmatic': 'Tether USD (Polygon)',
    'usdcmatic': 'USD Coin (Polygon)',
    'usdcsol': 'USD Coin (Solana)',
    'usdtsol': 'Tether USD (Solana)',
}

# How to call a network when warning the customer about it.
_NETWORK_NAMES = {
    'eth': 'Ethereum',
    'bsc': 'BNB Smart Chain',
    'trx': 'Tron',
    'sol': 'Solana',
    'ton': 'TON',
    'matic': 'Polygon',
    'arbitrum': 'Arbitrum One',
    'base': 'Base',
    'op': 'Optimism',
    'avaxc': 'Avalanche C-Chain',
    'zksync': 'zkSync Era',
    'algo': 'Algorand',
    'ada': 'Cardano',
    'xlm': 'Stellar',
    'near': 'NEAR',
}

# Fallback for tickers missing from the snapshot: NOWPayments qualifies
# tokens with a network suffix (usdttrc20, bnbbsc, ...)
_NETWORK_SUFFIX_RE = re.compile(r'(trc20|erc20|bep20|bsc|sol|matic|mainnet|20)$')


def currency_name(ticker: str) -> str:
    code = ticker.lower()
    return (_NAME_OVERRIDES.get(code)
            or _SNAPSHOT.get(code, {}).get('name')
            or _UNLISTED_NAMES.get(code)
            or ticker.upper())


def base_ticker(ticker: str) -> str:
    """usdcsol -> usdc, bnbmainnet -> bnb; unchanged when nothing to strip."""
    code = ticker.lower()
    if code in _SNAPSHOT:
        return _SNAPSHOT[code]['ticker']
    return _NETWORK_SUFFIX_RE.sub('', code) or code


def display_ticker(ticker: str) -> str:
    """The ticker a customer's wallet actually shows, e.g. USDC not USDCSOL."""
    return base_ticker(ticker).upper()


def foreign_network(ticker: str, network=None):
    """
    Name of the network the customer has to pick in their wallet, or None.

    Only tokens and coins bridged to another chain have one worth naming
    (USDT on Tron, ETH on Base): there, sending over the wrong network loses
    the money. A coin on its own chain (Monero, Bitcoin) has no "network"
    to choose. ``network`` is what NOWPayments reported for the payment;
    the snapshot is used when it did not report one.
    """
    code = ticker.lower()
    network = (network or _SNAPSHOT.get(code, {}).get('network') or '').lower()
    if not network or network in (code, base_ticker(code)):
        return None
    return _NETWORK_NAMES.get(network, network.upper())


def memo_label(ticker: str):
    """What the extra payment identifier is called for this currency."""
    code = ticker.lower()
    network = _SNAPSHOT.get(code, {}).get('network') or base_ticker(code)
    return _('Destination tag') if network == 'xrp' else _('Memo')


# ---- wallet links ----------------------------------------------------------
#
# Only for coins on their own chain, listed one by one. A link for a token
# has to name the token; a wallet that ignores that part would send the
# chain's own coin instead (25 SOL rather than 25 USDC). With native coins
# the worst a sloppy wallet can do is drop the amount.

# BIP21-family URI schemes (`amount` in decimal, `label` = recipient name,
# `message` = description).
_BIP21_SCHEMES = {
    'btc': 'bitcoin',
    'ltc': 'litecoin',
    'doge': 'dogecoin',
    'dash': 'dash',
    'bch': 'bitcoincash',
    'zec': 'zcash',
    'dgb': 'digibyte',
}

# EIP-681 chain ids for the native coin of EVM chains (amount in wei).
_EVM_NATIVE_CHAINS = {
    'eth': 1,
    'etharb': 42161,
    'ethbase': 8453,
    'bnbbsc': 56,
    'maticmainnet': 137,
}


def _base_units(amount, decimals: int) -> int:
    return int(Decimal(str(amount)).scaleb(decimals))


def plain_amount(value) -> str:
    """
    Amount as a plain decimal string. The API returns JSON numbers, and
    str() of a small float gives scientific notation (1e-05) which no
    wallet accepts.
    """
    return format(Decimal(str(value)), 'f')


def approx_amount(value, digits: int = 4) -> str:
    """An amount rounded to a few significant digits, for estimates."""
    d = Decimal(str(value))
    if d == 0:
        return '0'
    rounded = round(d, digits - d.adjusted() - 1)
    return plain_amount(rounded.normalize() if rounded != rounded.to_integral() else rounded.to_integral())


def _build(scheme, address, params):
    query = urlencode([(k, str(v)) for k, v in params if v], quote_via=quote)
    if address.lower().startswith(scheme + ':'):
        # e.g. Bitcoin Cash addresses already carry the scheme prefix
        return '{}?{}'.format(address, query) if query else address
    return '{}:{}?{}'.format(scheme, address, query) if query else \
        '{}:{}'.format(scheme, address)


def payment_uri(currency: str, address: str, amount, label=None,
                description=None, extra_id=None) -> str:
    """
    Builds a wallet URI for QR codes. `label` (the recipient name shown in
    the wallet's send screen) and `description` are local hints for the
    customer's wallet; they are never transmitted on-chain.

    Falls back to the bare address for currencies without a well-known,
    widely implemented URI scheme (still scannable by most wallets). This
    includes all tokens (see above) and memo currencies like XRP/XLM, whose URI drafts (XLS-2d/XLS-5d,
    SEP-7) are not consistently implemented — for those, the memo warning
    and copy buttons on the page are the safe path. Never invents
    parameters for schemes we don't know. `extra_id` is accepted for
    future schemes that can safely carry a memo/destination tag.
    """
    cur = currency.lower()
    if cur in _BIP21_SCHEMES:
        return _build(_BIP21_SCHEMES[cur], address, [
            ('amount', amount), ('label', label), ('message', description)])
    if cur == 'xmr':
        return _build('monero', address, [
            ('tx_amount', amount), ('recipient_name', label),
            ('tx_description', description)])
    if cur == 'sol':
        # Solana Pay: https://docs.solanapay.com/spec
        return _build('solana', address, [
            ('amount', amount), ('label', label), ('message', description)])
    if cur in ('nano', 'xno'):
        # nano URIs carry the amount in raw units (1 NANO = 10^30 raw)
        return _build('nano', address, [('amount', _base_units(amount, 30))])
    if cur == 'kas':
        return _build('kaspa', address, [('amount', amount)])
    if cur == 'ton':
        # https://docs.ton.org/develop/dapps/ton-connect/deep-links (nanotons)
        return 'ton://transfer/{}?amount={}'.format(quote(address), _base_units(amount, 9))
    if cur == 'algo':
        # ARC-26 (microalgos)
        return 'algorand://{}?amount={}'.format(quote(address), _base_units(amount, 6))
    if cur in _EVM_NATIVE_CHAINS:
        # EIP-681: ethereum:<address>[@<chain>]?value=<wei>
        chain = _EVM_NATIVE_CHAINS[cur]
        target = address if chain == 1 else '{}@{}'.format(address, chain)
        return 'ethereum:{}?value={}'.format(target, _base_units(amount, 18))
    return address
