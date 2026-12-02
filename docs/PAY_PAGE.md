# Pay page design

Why the pay page (`templates/pretix_nowpayments/pay.html`, `pay.css`,
`pay.js`) looks and behaves the way it does. Read this before changing it.

![Pay page on desktop](img/pay-desktop.png)

The customer arrives having already decided to buy. From here the page has
three jobs: get the right amount to the right address, keep the customer calm
while a slow and unfamiliar process runs, and make it obvious the moment it
has worked.

## Decisions

**The amount is the largest thing on the page, labelled "Send exactly".**
Sending slightly too little is the mistake that leaves an order unpaid, so the
exact figure gets the emphasis and its own copy button. The shop currency
total sits in the header as an anchor, because that is the price the customer
agreed to. Showing both the crypto amount and the local currency follows the
Bitcoin Design Guide [1]. After a partial payment the page asks only for the
rest, in the field, the copy button and the QR code.

**The address is split into groups of four, with both ends in bold.** People
check long addresses by glancing at the first and last characters, which is
what address-swapping attacks exploit: lookalike addresses are generated to
match exactly those characters [2], and most wallets do not warn about it [3].
Grouping makes the whole string comparable a few characters at a time.
Digits are colored differently from letters so look-alikes (0/O, 1/l) can be
told apart.
Research on comparing key fingerprints found that people do this poorly with
unstructured strings and that representation matters [4]. The hint under the
address asks for the comparison at the moment it is useful: after pasting.

**Payment details disappear once the payment is seen.** From "seen on the
network" onwards the address, amount and QR code are replaced by "We have your
payment … do not send it again". An anxious customer facing a QR code and a
spinner may pay twice; removing the instructions removes the option.

**Three named steps instead of a spinner.** A crypto payment takes minutes and
the customer cannot see why. Waits feel longer when they are uncertain or
unexplained [5], and people value a service more, and forgive the wait, when
they can see the work being done [6]. So the page shows where the payment is
(send, seen, confirmed), says in words what happens next and whether anything
is left to do, and prints "Last checked at …" after every poll as proof it is
still alive. If the connection drops, it says so instead of freezing.

**The price timer is calm.** The exchange rate is only held for a while, and
that is worth saying. But countdowns used as pressure make shoppers
distrustful [7], and a rushed customer makes mistakes with irreversible money.
The timer is small, neutral in color, and the sentence says what happens when
it runs out (the amount is recalculated), which is nothing bad.

**The page wears the shop's color.** Customers judge whether a payment page is
safe largely by how it looks and whether anything is ambiguous [8], and this
page is not part of the shop's normal layout. It takes the event's primary
color for the main button and the active step, and opens with the event name,
order code and total, so it reads as the same shop.

**On a phone the wallet button comes first, on a computer the QR code does.**
A phone cannot scan its own screen; someone at a computer usually has their
wallet on their phone. Each layout leads with the action that works there.

**Success gets a moment.** When the payment is confirmed the page shows
"Payment complete" for a second and a half before moving to the order. It is
the only animation on the page besides the small "alive" pulse.

## Constraints to keep

- Works without JavaScript: all information is in the HTML, the QR toggle is
  CSS only, values are selectable with one tap, and the page reloads itself.
- No third-party requests: no web fonts, no CDN, logos are bundled.
- pretix's content security policy forbids inline styles, which is why the
  shop color is applied from `pay.js` (the default purple shows otherwise).
- Light or dark follows the visitor's system setting. There is no switch,
  the same as in pretix itself.
- The QR code is always dark on white, also in dark mode, so it scans.
- Text in the address element has no whitespace between the groups, so
  copying it by hand gives a valid address (there is a test for this).

## Sources

1. Bitcoin Design Guide, payments: <https://bitcoin.design/guide/payments/send>
2. Tsuchiya et al., "Blockchain Address Poisoning", 2025:
   <https://arxiv.org/html/2501.16681v1>
3. Guan and Li, "Ethereum Crypto Wallets under Address Poisoning: How Usable
   and Secure Are They?", 2025: <https://arxiv.org/abs/2508.12107v1>
4. Tan et al., "Can Unicorns Help Users Compare Crypto Key Fingerprints?",
   CHI 2017: <https://users.ece.cmu.edu/~lbauer/papers/2017/chi2017-fingerprints-author.pdf>
5. Maister, "The Psychology of Waiting Lines", 1985: <https://davidmaister.com/?p=747>
6. Buell and Norton, "The Labor Illusion: How Operational Transparency
   Increases Perceived Value", Management Science 57(9), 2011:
   <https://pubsonline.informs.org/doi/fpi/10.1287/mnsc.1110.1376>
7. Tiemessen, "The time is ticking: the effect of deceptive countdown timers
   on consumers' buying behavior and experience", 2022:
   <https://cs.ru.nl/masters-theses/2022/J_Tiemessen___The_time_is_ticking:_the_effect_of_deceptive_countdown_timers_on_consumers'_buying_behavior_and_experience.pdf>
8. Baymard Institute, "How Users Perceive Security During the Checkout Flow":
   <https://baymard.com/research-articles/perceived-security-of-payment-form>

These sources informed the design; none of them tested this page. The claims
above about what customers will do here are reasoned from them, not measured.
