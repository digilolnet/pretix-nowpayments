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

import hashlib
import hmac
import pytest

from pretix_nowpayments import ipn


def _sign(secret, canonical):
    return hmac.new(secret.encode(), canonical.encode(), hashlib.sha512).hexdigest()


def test_keys_are_sorted_recursively():
    body = '{"b": 1, "a": {"d": [{"z": 1, "y": 2}], "c": null}}'
    assert ipn.canonical_json(body) == '{"a":{"c":null,"d":[{"y":2,"z":1}]},"b":1}'


@pytest.mark.parametrize('number', [
    '1e-7', '1.2e-7', '1e+21', '25', '25.5', '0.17070286', '-0', '12345678901234567890',
])
def test_numbers_keep_their_exact_text(number):
    # JavaScript and Python disagree on how to print these (1e-7 vs 1e-07),
    # so they must pass through untouched for the HMAC to match.
    assert ipn.canonical_json('{"n": %s}' % number) == '{"n":%s}' % number


def test_strings_are_not_ascii_escaped():
    body = '{"order_description": "Order A1 for Monerokon – Praha \\"25\\""}'
    assert ipn.canonical_json(body) == (
        '{"order_description":"Order A1 for Monerokon – Praha \\"25\\""}')


def test_literals():
    assert ipn.canonical_json('[true, false, null]') == '[true,false,null]'


def test_verify_accepts_signature_over_canonical_form():
    body = '{"payment_status": "finished", "fee": {"b": 1e-7, "a": "é"}}'
    sig = _sign('secret', '{"fee":{"a":"é","b":1e-7},"payment_status":"finished"}')
    assert ipn.verify('secret', body, sig)
    assert ipn.verify('secret', body, sig.upper())
    assert not ipn.verify('other', body, sig)
    assert not ipn.verify('secret', body.replace('finished', 'waiting'), sig)


@pytest.mark.parametrize('body', ['', 'not json', '{"a": NaN}', '{"a": Infinity}'])
def test_verify_rejects_invalid_json(body):
    assert not ipn.verify('secret', body, 'ab' * 64)
