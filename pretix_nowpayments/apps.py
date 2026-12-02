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

from django.utils.translation import gettext_lazy as _
from pretix.base.plugins import PluginConfig

from . import __version__


class PluginApp(PluginConfig):
    default = True
    name = "pretix_nowpayments"
    verbose_name = "NOWPayments"

    class PretixPluginMeta:
        name = _("NOWPayments")
        author = "Digilol"
        description = _(
            "Accept cryptocurrency payments (Monero, Bitcoin and more) via NOWPayments. "
            "Customers pay directly to a deposit address and never leave your shop."
        )
        visible = True
        version = __version__
        category = "PAYMENT"
        # log_entry_types registry is available from 2025.1
        compatibility = "pretix>=2025.1.0"
        settings_links = [
            ((_("Payment"), _("NOWPayments")),
             "control:event.settings.payment.provider", {"provider": "nowpayments"}),
        ]

    def ready(self):
        from . import signals  # NOQA
