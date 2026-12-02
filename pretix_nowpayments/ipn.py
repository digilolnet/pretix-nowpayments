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
Verification of NOWPayments IPN callbacks.

NOWPayments signs ``JSON.stringify()`` of the callback body with its keys
sorted recursively, using HMAC-SHA512 and the account's IPN secret. To
verify, we have to reproduce that string byte for byte.

A plain ``json.dumps(json.loads(body), sort_keys=True)`` round trip is not
enough: Python and JavaScript format some numbers differently (``1e-7`` vs
``1e-07``) and Python escapes non-ASCII characters by default. Both occur
in real callbacks (dust amounts, fees, event names in the order
description), so numbers are kept as the exact text that was received and
strings are emitted unescaped.
"""

import hashlib
import hmac
import json


class _Number(str):
    """A JSON number kept as its original source text."""


def canonical_json(body: str) -> str:
    """
    Re-serializes a JSON document the way NOWPayments does before signing.
    Raises ValueError for anything that isn't valid JSON.
    """
    return _dump(json.loads(body, parse_float=_Number, parse_int=_Number,
                            parse_constant=_reject_constant))


def _reject_constant(name):
    raise ValueError('Invalid JSON constant: {}'.format(name))


def _dump(value) -> str:
    if isinstance(value, _Number):
        return str(value)
    if isinstance(value, dict):
        return '{' + ','.join(
            _dump_str(k) + ':' + _dump(v) for k, v in sorted(value.items())
        ) + '}'
    if isinstance(value, list):
        return '[' + ','.join(_dump(v) for v in value) + ']'
    if isinstance(value, str):
        return _dump_str(value)
    # true / false / null
    return json.dumps(value)


def _dump_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def signature(ipn_secret: str, body: str) -> str:
    return hmac.new(ipn_secret.encode(), canonical_json(body).encode(),
                    hashlib.sha512).hexdigest()


def verify(ipn_secret: str, body: str, received_signature: str) -> bool:
    """Whether ``received_signature`` is valid for ``body``. Never raises."""
    try:
        expected = signature(ipn_secret, body)
    except (ValueError, RecursionError):
        return False
    return hmac.compare_digest(expected, received_signature.strip().lower())
