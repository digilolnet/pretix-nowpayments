# Seeds the dev instance with a test event and a pending NOWPayments payment
# so the pay page / status endpoint / webhook can be exercised without a real
# NOWPayments account. Run:
#
#   dev/run.sh shell < dev/seed.py
#
from datetime import timedelta
from decimal import Decimal

from django.utils.timezone import now
from django_scopes import scopes_disabled

from pretix.base.models import (
    Event, Item, Order, OrderPosition, Organizer, Quota, Team, User,
)

with scopes_disabled():
    o, _ = Organizer.objects.get_or_create(slug='digilol', defaults={'name': 'Digilol'})
    # give the default admin user access without needing "admin mode"
    team, _ = Team.objects.get_or_create(
        organizer=o, name='Admins',
        defaults=dict(all_events=True, all_event_permissions=True,
                      all_organizer_permissions=True),
    )
    team.members.add(*User.objects.filter(email='admin@localhost'))

    event, created = Event.objects.get_or_create(
        organizer=o, slug='conf',
        defaults=dict(
            name='Test Conf',
            currency='EUR',
            date_from=now() + timedelta(days=30),
            live=True,
            plugins='pretix_nowpayments',
        ),
    )
    if 'pretix_nowpayments' not in (event.plugins or ''):
        event.plugins = ((event.plugins + ',') if event.plugins else '') + 'pretix_nowpayments'
        event.save()

    if created:  # never overwrite credentials entered in the UI
        event.settings.payment_nowpayments__enabled = True
        event.settings.payment_nowpayments_endpoint = 'sandbox'
        event.settings.payment_nowpayments_api_key = 'dummy-api-key'
        event.settings.payment_nowpayments_ipn = 'test-ipn-secret'
        event.settings.payment_nowpayments_currencies = 'xmr,btc,xlm'
        event.settings.payment_nowpayments_confirm_on = 'confirmed'
        event.settings.payment_nowpayments_email = 'support@example.com'

    quota, _ = Quota.objects.get_or_create(event=event, name='Tickets', defaults={'size': 100})
    item, _ = Item.objects.get_or_create(event=event, name='Ticket',
                                         defaults={'default_price': Decimal('25.00')})
    quota.items.add(item)

    order = Order.objects.filter(event=event, code='NPTEST').first()
    if not order:
        order = Order.objects.create(
            code='NPTEST', event=event, email='buyer@example.com',
            status=Order.STATUS_PENDING, datetime=now(),
            expires=now() + timedelta(days=10),
            total=Decimal('25.00'),
            sales_channel=o.sales_channels.get(identifier='web'),
        )
        OrderPosition.objects.create(order=order, item=item, variation=None,
                                     price=Decimal('25.00'))

    payment = order.payments.filter(provider='nowpayments').first()
    if not payment:
        payment = order.payments.create(
            provider='nowpayments',
            amount=order.total,
            state='created',
        )
    payment.info_data = {
        'payment_id': '4945313',
        'pay_address': '888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkRxbANsAnjyPbb3iQ1YBRk1UXcdRsiKc9dhwMVgN5S9cQUiyoogDavup3H',
        'pay_amount': '0.17070286',
        'pay_currency': 'xmr',
        'payin_extra_id': None,
        'network': 'xmr',
        'purchase_id': '5837122',
        'created_at': now().isoformat(),
    }
    payment.save(update_fields=['info'])
    print('SEEDED order=%s secret=%s payment_local_id=%s state=%s' % (
        order.code, order.secret, payment.local_id, payment.state))
