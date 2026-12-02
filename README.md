# NOWPayments for pretix

A [pretix](https://github.com/pretix/pretix) plugin for accepting Monero,
Bitcoin and 350+ other cryptocurrencies through
[NOWPayments](https://nowpayments.io/). Enable it per event under
*Settings → Plugins*.

![Pay page](docs/img/pay-desktop.png)

With the plugin enabled:

- Customers choose a cryptocurrency at checkout and pay on a page served by
  your own pretix: address, exact amount, QR code and a wallet link. Nothing
  is loaded from NOWPayments or any other third party, and the page works
  without JavaScript.
- The page follows the payment (sent, seen on the network, confirmed) and
  forwards to the ticket once it is paid.
- You decide which currencies to offer. Any NOWPayments ticker works,
  including tokens (the network is shown) and currencies that need a memo or
  destination tag (shown as a required field).
- Partial payments are detected and the customer is asked for the rest.
- Orders are marked as paid on `confirmed` (faster) or `finished` (funds
  settled), your choice.

NOWPayments has no refund API; refunds are done by hand from your own wallet.

## Installation

Install it into the Python environment that runs pretix:

```
pip install git+https://github.com/digilolnet/pretix-nowpayments
```

Requires pretix >= 2025.1 (tested with 2026.10).

Or use the container image, which is the official `pretix/standalone` image
with this plugin and
[pretix-optional-email](https://github.com/digilolnet/pretix-optional-email)
(checkout without an email address) preinstalled:

```
docker pull ghcr.io/digilolnet/pretix-nowpayments:latest
```

Use it exactly like `pretix/standalone`. Tags: `<pretix version>` and `latest`
follow `master`; `<pretix version>-<commit>` never changes.

## Setup

[docs/SETUP.md](docs/SETUP.md) walks through it in about ten minutes: create
an API key and IPN secret in the NOWPayments dashboard, then enter them under
*Settings → Payment → NOWPayments* in pretix.

## How it works

All NOWPayments API calls are made by pretix, server to server. When an order
is placed, the plugin creates a payment at NOWPayments and shows the deposit
address it gets back. NOWPayments then reports status changes to
`/<organizer>/<event>/nowpayments/webhook/`, signed with your IPN secret. If
a notification is missed, the plugin asks NOWPayments itself: once a minute
while the customer has the pay page open, and every ten minutes from pretix's
periodic task.

| Module | Responsibility |
| --- | --- |
| `api.py` | HTTP client for the NOWPayments REST API |
| `ipn.py` | Verifying the signature of notifications |
| `services.py` | Payment state handling shared by webhook, pay page and periodic task |
| `payment.py` | The pretix payment provider (settings, checkout, backend) |
| `views.py` | Webhook, pay page and its status endpoint |
| `currencies.py` | Currency names, networks and wallet links |

The design of the pay page, and the research behind it, is written up in
[docs/PAY_PAGE.md](docs/PAY_PAGE.md).

## Development

```
pip install -e ".[dev]"
pytest tests
flake8 pretix_nowpayments tests && isort -c pretix_nowpayments tests
```

The tests run against the installed pretix with its own test settings (SQLite,
no services needed); all NOWPayments API calls are mocked.

To try the plugin in a real pretix, `dev/run.sh` runs one straight from the
virtualenv. NOWPayments has to reach it to deliver notifications, so
`--tunnel` puts it behind a Cloudflare quick tunnel:

```
dev/run.sh --tunnel                # prints the public URL
dev/run.sh shell < dev/seed.py     # test event with a pending payment
```

`dev/update_currencies.py` refreshes the bundled currency list and logos from
NOWPayments. To move to a new pretix release, change `PRETIX_VERSION` in the
`Dockerfile`; CI tests against that version before building the image.

## License

Copyright 2023 İrem Kuyucu and 2026 Laurynas Četyrkinas at
[Digilol](https://www.digilol.net).

Released under the terms of the
[GNU Affero General Public License, version 3](LICENSE) or later. The coin
logos in `pretix_nowpayments/static/pretix_nowpayments/coins/` are provided by
NOWPayments and belong to their respective projects.

Need a custom pretix plugin? Reach us at [Digilol](https://www.digilol.net).
