from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from apps.businesses.models import Business, BusinessOwner
from apps.businesses.services import OPERATOR_GROUP_NAME
from apps.payables.deletion_services import delete_payable
from apps.payables.models import Payable
from apps.payables.services import mark_payable_as_paid, reopen_payable
from apps.revenues.services import paid_expenses_total

from .models import CardInvoice, CardPurchase, CreditCard
from .services import (
    add_purchase,
    create_card,
    default_period,
    due_date_for,
    remove_purchase,
)

User = get_user_model()


class CardBase(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.other = Business.objects.create(name='Empresa B')
        self.user = User.objects.create_user(username='dono', password='senha12345')
        self.other_user = User.objects.create_user(username='outro', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        BusinessOwner.objects.create(user=self.other_user, business=self.other)
        self.card = create_card(self.business, 'Nubank', 15)

    def buy(self, amount='100.00', description='Compra', year=2026, month=5, card=None):
        return add_purchase(
            self.business, self.user, card or self.card, year, month,
            date(year, month, 1), description, Decimal(amount),
        )


class CardServiceTests(CardBase):
    def test_first_purchase_creates_invoice_and_payable(self):
        self.buy('100.00')
        invoice = CardInvoice.objects.get(card=self.card)
        self.assertEqual(invoice.due_date, date(2026, 5, 15))
        self.assertEqual(invoice.payable.original_amount, Decimal('100.00'))
        self.assertEqual(invoice.payable.due_date, date(2026, 5, 15))
        self.assertEqual(invoice.payable.status, Payable.STATUS_PENDING)
        self.assertIn('Nubank', invoice.payable.description)

    def test_purchases_sum_into_single_payable(self):
        self.buy('100.00')
        self.buy('50.50')
        self.assertEqual(CardInvoice.objects.count(), 1)
        self.assertEqual(Payable.objects.count(), 1)
        self.assertEqual(Payable.objects.get().original_amount, Decimal('150.50'))

    def test_other_month_is_other_invoice(self):
        self.buy('100.00', month=5)
        self.buy('70.00', month=6)
        self.assertEqual(CardInvoice.objects.count(), 2)
        self.assertEqual(Payable.objects.count(), 2)

    def test_remove_purchase_recalculates_and_keeps_history(self):
        first = self.buy('100.00')
        self.buy('50.00')
        remove_purchase(self.business, self.user, first)
        self.assertEqual(Payable.objects.get().original_amount, Decimal('50.00'))
        first.refresh_from_db()
        self.assertIsNotNone(first.removed_at)
        self.assertEqual(CardPurchase.objects.count(), 2)

    def test_removing_all_purchases_cancels_payable_and_new_one_reopens(self):
        purchase = self.buy('100.00')
        remove_purchase(self.business, self.user, purchase)
        payable = Payable.objects.get()
        self.assertEqual(payable.status, Payable.STATUS_CANCELLED)
        self.buy('30.00')
        payable.refresh_from_db()
        self.assertEqual(payable.status, Payable.STATUS_PENDING)
        self.assertEqual(payable.original_amount, Decimal('30.00'))

    def test_cannot_remove_twice(self):
        purchase = self.buy('100.00')
        self.buy('10.00')
        remove_purchase(self.business, self.user, purchase)
        with self.assertRaises(ValidationError):
            remove_purchase(self.business, self.user, purchase)

    def test_invalid_purchase_values_are_rejected(self):
        for amount in ('0', '-5', 'abc'):
            with self.subTest(amount=amount):
                with self.assertRaises(ValidationError):
                    add_purchase(
                        self.business, self.user, self.card, 2026, 5,
                        date(2026, 5, 1), 'X', amount,
                    )
        with self.assertRaises(ValidationError):
            add_purchase(
                self.business, self.user, self.card, 2026, 5, date(2026, 5, 1), '  ', '10',
            )
        self.assertEqual(Payable.objects.count(), 0)

    def test_due_day_31_recedes_in_short_months(self):
        card = create_card(self.business, 'Itaú', 31)
        self.assertEqual(due_date_for(card, 2026, 2), date(2026, 2, 28))
        self.assertEqual(due_date_for(card, 2028, 2), date(2028, 2, 29))
        self.assertEqual(due_date_for(card, 2026, 4), date(2026, 4, 30))

    def test_default_period_is_next_due_invoice(self):
        self.assertEqual(default_period(self.card, date(2026, 5, 10)), (2026, 5))
        self.assertEqual(default_period(self.card, date(2026, 5, 15)), (2026, 5))
        self.assertEqual(default_period(self.card, date(2026, 5, 16)), (2026, 6))
        self.assertEqual(default_period(self.card, date(2026, 12, 20)), (2027, 1))

    def test_duplicate_card_name_is_rejected_per_business(self):
        with self.assertRaises(ValidationError):
            create_card(self.business, 'nubank', 10)
        self.assertIsNotNone(create_card(self.other, 'Nubank', 10))

    def test_invalid_due_day_is_rejected(self):
        for day in (0, 32):
            with self.assertRaises(ValidationError):
                create_card(self.business, f'Cartão {day}', day)

    def test_inactive_card_rejects_purchases(self):
        self.card.is_active = False
        self.card.save()
        with self.assertRaises(ValidationError):
            self.buy('10.00')

    def test_card_of_other_business_is_rejected(self):
        with self.assertRaises(ValidationError):
            add_purchase(
                self.other, self.other_user, self.card, 2026, 5,
                date(2026, 5, 1), 'X', Decimal('10.00'),
            )
        self.assertEqual(CardPurchase.objects.count(), 0)


class CardExpenseTests(CardBase):
    def test_invoice_counts_as_expense_only_when_paid_and_once(self):
        self.buy('100.00')
        self.buy('50.00')
        start, end = date(2026, 5, 1), date(2026, 5, 31)
        self.assertEqual(paid_expenses_total(self.business, start, end), Decimal('0.00'))
        mark_payable_as_paid(Payable.objects.get(), self.user)
        self.assertEqual(paid_expenses_total(self.business, start, end), Decimal('150.00'))
        self.assertEqual(paid_expenses_total(self.business, date(2026, 6, 1), date(2026, 6, 30)), Decimal('0.00'))

    def test_paid_invoice_blocks_changes_until_reopened(self):
        purchase = self.buy('100.00')
        mark_payable_as_paid(Payable.objects.get(), self.user)
        with self.assertRaises(ValidationError):
            self.buy('10.00')
        with self.assertRaises(ValidationError):
            remove_purchase(self.business, self.user, purchase)
        self.assertEqual(Payable.objects.get().original_amount, Decimal('100.00'))
        reopen_payable(Payable.objects.get())
        self.buy('10.00')
        self.assertEqual(Payable.objects.get().original_amount, Decimal('110.00'))

    def test_invoice_payable_cannot_be_deleted_by_service(self):
        self.buy('100.00')
        payable = Payable.objects.get()
        with self.assertRaises(ValidationError):
            delete_payable(self.business, payable.pk, self.user, 'single')
        self.assertTrue(Payable.objects.filter(pk=payable.pk).exists())


class CardViewTests(CardBase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='dono', password='senha12345')

    def detail_url(self, card=None, year=2026, month=5):
        return f"{reverse('cards:card_detail', args=[(card or self.card).pk])}?year={year}&month={month}"

    def test_requires_login(self):
        response = Client().get(reverse('cards:card_list'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_list_and_create_card(self):
        response = self.client.get(reverse('cards:card_list'))
        self.assertContains(response, 'Nubank')
        response = self.client.post(reverse('cards:card_create'), {'name': 'Inter', 'due_day': 8})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(CreditCard.objects.filter(business=self.business, name='Inter').exists())

    def test_create_card_duplicate_shows_error(self):
        response = self.client.post(reverse('cards:card_create'), {'name': 'Nubank', 'due_day': 8})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Já existe um cartão')

    def test_post_purchase_through_view(self):
        response = self.client.post(reverse('cards:purchase_create', args=[self.card.pk]), {
            'year': 2026, 'month': 5, 'date': '2026-05-03',
            'description': 'Mercado', 'amount': '89.90',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Payable.objects.get().original_amount, Decimal('89.90'))
        page = self.client.get(self.detail_url())
        self.assertContains(page, 'Mercado')
        self.assertContains(page, '89,90')

    def test_invalid_purchase_through_view_creates_nothing(self):
        self.client.post(reverse('cards:purchase_create', args=[self.card.pk]), {
            'year': 2026, 'month': 5, 'date': '2026-05-03',
            'description': 'Mercado', 'amount': '-1',
        })
        self.assertEqual(CardPurchase.objects.count(), 0)

    def test_remove_purchase_through_view(self):
        purchase = self.buy('100.00')
        self.buy('20.00')
        response = self.client.post(reverse('cards:purchase_remove', args=[purchase.pk]))
        self.assertEqual(response.status_code, 302)
        purchase.refresh_from_db()
        self.assertIsNotNone(purchase.removed_at)
        self.assertEqual(Payable.objects.get().original_amount, Decimal('20.00'))

    def test_other_business_cannot_access_card_or_purchases(self):
        purchase = self.buy('100.00')
        other_client = Client()
        other_client.login(username='outro', password='senha12345')
        self.assertEqual(other_client.get(self.detail_url()).status_code, 404)
        response = other_client.post(reverse('cards:purchase_create', args=[self.card.pk]), {
            'year': 2026, 'month': 5, 'date': '2026-05-03',
            'description': 'Invasão', 'amount': '10.00',
        })
        self.assertEqual(response.status_code, 404)
        response = other_client.post(reverse('cards:purchase_remove', args=[purchase.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(other_client.get(reverse('cards:card_list')), 'Nubank')
        purchase.refresh_from_db()
        self.assertIsNone(purchase.removed_at)
        self.assertEqual(CardPurchase.objects.count(), 1)

    def test_invoice_payable_cannot_be_edited_or_deleted_via_payables_views(self):
        self.buy('100.00')
        payable = Payable.objects.get()
        target = self.detail_url()
        for name in ('payable_update', 'payable_delete'):
            response = self.client.get(reverse(f'payables:{name}', args=[payable.pk]))
            self.assertEqual(response.status_code, 302)
            self.assertIn('/cartoes/', response.url)
        response = self.client.post(reverse('payables:payable_update', args=[payable.pk]), {
            'description': 'Hack', 'supplier_name': '', 'original_amount': '1.00',
            'due_date': '2026-05-15',
        })
        self.assertEqual(response.status_code, 302)
        response = self.client.post(
            reverse('payables:payable_delete', args=[payable.pk]), {'scope': 'single'},
        )
        self.assertEqual(response.status_code, 302)
        payable.refresh_from_db()
        self.assertEqual(payable.original_amount, Decimal('100.00'))
        self.assertNotEqual(payable.description, 'Hack')
        self.assertTrue(Payable.objects.filter(pk=payable.pk).exists())
        self.assertIn(target.split('?')[0], self.client.get(
            reverse('payables:payable_update', args=[payable.pk])).url)

    def test_invoice_payable_can_still_be_paid_and_reopened(self):
        self.buy('100.00')
        payable = Payable.objects.get()
        self.client.post(reverse('payables:payable_mark_paid', args=[payable.pk]))
        payable.refresh_from_db()
        self.assertEqual(payable.status, Payable.STATUS_PAID)
        page = self.client.get(self.detail_url())
        self.assertContains(page, 'Fatura paga')
        self.client.post(reverse('payables:payable_reopen', args=[payable.pk]))
        payable.refresh_from_db()
        self.assertEqual(payable.status, Payable.STATUS_PENDING)

    def test_operator_is_denied(self):
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.assertEqual(self.client.get(reverse('cards:card_list')).status_code, 403)
        self.assertEqual(self.client.get(self.detail_url()).status_code, 403)

    def test_menu_link_hidden_for_operator(self):
        self.assertContains(self.client.get(reverse('cards:card_list')), reverse('cards:card_list'))
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        response = self.client.get(reverse('revenues:dashboard'))
        self.assertNotContains(response, f'href="{reverse("cards:card_list")}"')
