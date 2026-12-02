# Creates one order per distinct visual state of the plugin's pages and
# prints a URL list for previewing them. Run:
#
#   dev/run.sh shell < dev/seed_states.py
#
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils.timezone import now
from django_scopes import scopes_disabled

from pretix.base.models import Event, Item, Order, OrderPosition

BASE = settings.SITE_URL + '/digilol/conf'

XMR_ADDR = ('888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkRxbANsAnjyPbb3iQ1YBRk1UXcd'
            'RsiKc9dhwMVgN5S9cQUiyoogDavup3H')

STATES = [
    # code, info_data extras, callback (None = no update yet)
    ('NPWAIT', {
        'payment_id': '9000001', 'pay_address': XMR_ADDR,
        'pay_amount': '0.17070286', 'pay_currency': 'xmr', 'network': 'xmr',
    }, None, 'pay page: waiting (XMR, QR, no memo)'),
    ('NPMEMO', {
        'payment_id': '9000002', 'pay_address': 'rEb8TK3gBgk5auZkwc6sHnwrGVJH8DuaLh',
        'pay_amount': '48.5', 'pay_currency': 'xrp', 'network': 'xrp',
        'payin_extra_id': '355812842',
    }, None, 'pay page: waiting (XRP with memo/destination tag warning)'),
    ('NPPART', {
        'payment_id': '9000003', 'pay_address': XMR_ADDR,
        'pay_amount': '0.17070286', 'pay_currency': 'xmr', 'network': 'xmr',
    }, {
        'payment_id': 9000003, 'payment_status': 'partially_paid',
        'actually_paid': 0.09, 'pay_currency': 'xmr',
    }, 'pay page: partially paid (remaining-amount notice)'),
    ('NPQUOT', {
        'payment_id': '9000004', 'pay_address': XMR_ADDR,
        'pay_amount': '0.17070286', 'pay_currency': 'xmr', 'network': 'xmr',
        'quota_exceeded': True,
    }, {
        'payment_id': 9000004, 'payment_status': 'finished',
        'actually_paid': 0.17070286, 'pay_currency': 'xmr',
    }, 'pay page: paid but sold out (quota exceeded, contact email)'),
]

with scopes_disabled():
    event = Event.objects.get(slug='conf')
    item = Item.objects.get(event=event, name='Ticket')
    web = event.organizer.sales_channels.get(identifier='web')

    urls = []
    for code, info, callback, label in STATES:
        order = Order.objects.filter(event=event, code=code).first()
        if not order:
            order = Order.objects.create(
                code=code, event=event, email='buyer@example.com',
                status=Order.STATUS_PENDING, datetime=now(),
                expires=now() + timedelta(days=10), total=Decimal('25.00'),
                sales_channel=web,
            )
            OrderPosition.objects.create(order=order, item=item, variation=None,
                                         price=Decimal('25.00'))
        payment = (order.payments.filter(provider='nowpayments').first() or
                   order.payments.create(provider='nowpayments',
                                         amount=order.total, state='created'))
        if callback:
            info = dict(info, callback=callback)
        payment.info_data = info
        payment.save(update_fields=['info'])
        urls.append((label, '{}/nowpayments/pay/{}/{}/{}/'.format(
            BASE, code, order.secret, payment.local_id)))
        urls.append(('  └ same order, order status page (pending box)',
                     '{}/order/{}/{}/'.format(BASE, code, order.secret)))

    print()
    for label, url in urls:
        print('{}\n    {}'.format(label, url))
