# Setting up NOWPayments with pretix

About ten minutes. You need a NOWPayments account and a pretix that has this
plugin installed and is reachable from the internet over HTTPS.

## 1. NOWPayments dashboard

Sign in at <https://account.nowpayments.io>. Everything is under
**Settings → Payments**, which has four tabs.

1. **Payout wallets** – add at least one wallet. Whatever customers pay with
   is converted and sent there.
2. **API keys** – click **Add new API key** and copy the key.
3. **Instant payment notifications** – generate the **IPN secret key** and
   copy it. It is shown only once. If one already exists and you don't have
   it, *Regenerate* makes a new one, but the old one stops working at once.
   - **Webhook URL** is not needed; the plugin sends its own URL with each
     payment, which takes precedence over whatever is entered here.
   - **Recurring notifications** (optional, recommended): let NOWPayments
     repeat a notification a few times if your pretix did not answer.
     Repeats are harmless, the plugin ignores what it has already processed.
   - The webhook format (*All-Strings* or *Classic*) does not matter.
4. **Settings → Coins** – make sure the coins you want to accept are enabled.

## 2. pretix

1. Open your event, go to **Settings → Plugins** and enable **NOWPayments**.
2. Go to **Settings → Payment → NOWPayments** and fill in:

   | Field | Value |
   | --- | --- |
   | Enable payment method | on |
   | Endpoint | *Use production API to accept money* |
   | API key | the key from step 1.2 |
   | IPN secret key | the secret from step 1.3 |
   | Accepted cryptocurrencies | NOWPayments tickers, comma-separated, e.g. `xmr,btc,ltc` |
   | Mark order as paid on status | `confirmed` is faster for the customer; `finished` waits until the funds are in your payout wallet |
   | Contact e-mail | shown to customers when something needs manual help |

3. Save.

Tickers are the lowercase codes NOWPayments uses. Tokens include the network,
for example `usdttrc20` or `usdcsol`. The full list is in the API docs linked
in the NOWPayments dashboard sidebar.

## 3. Test it

1. Buy a ticket in your shop and choose **Cryptocurrency**.
2. After confirming the order you land on the pay page with an address, an
   amount and a QR code. Nothing is charged unless you actually send coins.
3. In NOWPayments under **Payments history** the payment appears within a
   minute as *Waiting*, with an order ID like `ABCDE-P-1`.
4. Send the amount to see the full flow: the page follows the payment and
   forwards to the ticket once it is confirmed. Otherwise the payment simply
   expires.

## If something does not work

- **"The selected currency is currently unavailable"** – the coin is not
  enabled under Settings → Coins, or the ticker is misspelled.
- **"Below the minimum amount"** – NOWPayments has a minimum per coin, usually
  the equivalent of a few euros. Cheap tickets may only work with some coins.
- **"Failed to contact NOWPayments"** – wrong API key, or the endpoint is set
  to sandbox while the key is a production one (or the other way round).
- **Paid, but the order stays pending** – NOWPayments could not reach
  `https://<your pretix>/<organizer>/<event>/nowpayments/webhook/`, or the
  IPN secret in pretix is not the current one. Orders still complete without
  the callback, because pretix also asks NOWPayments directly, but with a
  delay of up to ten minutes.
- **Refunds** – NOWPayments has no refund API; refund from your own wallet and
  mark the refund as done in pretix.
