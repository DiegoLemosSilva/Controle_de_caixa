from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse

from apps.businesses.models import Business, BusinessOwner

from .models import CardMachine, Revenue
from .services import (
    calculate_fee,
    cancel_revenue,
    create_revenue,
    net_total,
    totals,
    totals_by_day,
    totals_by_method,
)

User = get_user_model()


class RevenueBaseTestCase(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.other = Business.objects.create(name='Empresa B')
        self.user = User.objects.create_user(username='gerente', password='senha12345')
        self.other_user = User.objects.create_user(username='outro', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        BusinessOwner.objects.create(user=self.other_user, business=self.other)
        self.machine = CardMachine.objects.create(
            business=self.business, name='Stone',
            debit_rate=Decimal('1.50'), credit_rate=Decimal('3.50'),
        )
        self.other_machine = CardMachine.objects.create(
            business=self.other, name='Cielo',
            debit_rate=Decimal('2.00'), credit_rate=Decimal('4.00'),
        )
        self.day = date(2026, 5, 10)


class FeeCalculationTests(RevenueBaseTestCase):
    def test_calculate_fee_rounds_half_up_to_cents(self):
        fee, net = calculate_fee(Decimal('100.00'), Decimal('3.50'))
        self.assertEqual((fee, net), (Decimal('3.50'), Decimal('96.50')))
        fee, net = calculate_fee(Decimal('10.01'), Decimal('1.50'))  # 0,15015
        self.assertEqual((fee, net), (Decimal('0.15'), Decimal('9.86')))
        fee, net = calculate_fee(Decimal('0.10'), Decimal('5.00'))  # 0,005
        self.assertEqual((fee, net), (Decimal('0.01'), Decimal('0.09')))

    def test_debit_and_credit_use_their_own_rates(self):
        debit = create_revenue(
            self.business, self.user, self.day, 'debito', Decimal('200.00'), machine=self.machine
        )
        credit = create_revenue(
            self.business, self.user, self.day, 'credito', Decimal('200.00'), machine=self.machine
        )
        self.assertEqual((debit.fee_rate, debit.fee_amount, debit.net_amount),
                         (Decimal('1.50'), Decimal('3.00'), Decimal('197.00')))
        self.assertEqual((credit.fee_rate, credit.fee_amount, credit.net_amount),
                         (Decimal('3.50'), Decimal('7.00'), Decimal('193.00')))
        self.assertEqual(credit.gross_amount, Decimal('200.00'))

    def test_cash_and_pix_have_no_fee(self):
        for method in ('dinheiro', 'pix'):
            revenue = create_revenue(self.business, self.user, self.day, method, Decimal('80.00'))
            self.assertEqual(revenue.fee_amount, Decimal('0.00'))
            self.assertEqual(revenue.net_amount, Decimal('80.00'))
            self.assertIsNone(revenue.machine)

    def test_changing_machine_rate_does_not_change_old_revenues(self):
        revenue = create_revenue(
            self.business, self.user, self.day, 'credito', Decimal('100.00'), machine=self.machine
        )
        self.machine.credit_rate = Decimal('10.00')
        self.machine.save()
        revenue.refresh_from_db()
        self.assertEqual(revenue.fee_rate, Decimal('3.50'))
        self.assertEqual(revenue.net_amount, Decimal('96.50'))
        newer = create_revenue(
            self.business, self.user, self.day, 'credito', Decimal('100.00'), machine=self.machine
        )
        self.assertEqual(newer.net_amount, Decimal('90.00'))


class CreateRevenueValidationTests(RevenueBaseTestCase):
    def test_card_requires_machine(self):
        with self.assertRaises(ValidationError):
            create_revenue(self.business, self.user, self.day, 'credito', Decimal('10.00'))

    def test_cash_and_pix_reject_machine(self):
        with self.assertRaises(ValidationError):
            create_revenue(
                self.business, self.user, self.day, 'pix', Decimal('10.00'), machine=self.machine
            )

    def test_machine_from_other_business_is_rejected(self):
        with self.assertRaises(ValidationError):
            create_revenue(
                self.business, self.user, self.day, 'debito', Decimal('10.00'),
                machine=self.other_machine,
            )

    def test_inactive_machine_is_rejected(self):
        self.machine.is_active = False
        self.machine.save()
        with self.assertRaises(ValidationError):
            create_revenue(
                self.business, self.user, self.day, 'debito', Decimal('10.00'), machine=self.machine
            )

    def test_invalid_amounts_and_methods_are_rejected(self):
        for value in ('0', '-1', 'abc', 'NaN', 'Infinity', '99999999999999'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                create_revenue(self.business, self.user, self.day, 'pix', value)
        with self.assertRaises(ValidationError):
            create_revenue(self.business, self.user, self.day, 'fiado', Decimal('10.00'))
        with self.assertRaises(ValidationError):
            create_revenue(self.business, self.user, self.day, 'outro', Decimal('10.00'))

    def test_any_past_date_can_be_posted(self):
        revenue = create_revenue(
            self.business, self.user, date(2020, 1, 1), 'pix', Decimal('10.00')
        )
        self.assertEqual(revenue.date, date(2020, 1, 1))

    def test_database_rejects_invalid_rates_and_amounts(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            CardMachine.objects.create(
                business=self.business, name='Ruim', debit_rate=Decimal('101'), credit_rate=0
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Revenue.objects.create(
                business=self.business, date=self.day, method='pix',
                gross_amount=Decimal('0.00'), net_amount=Decimal('0.00'), created_by=self.user,
            )

    def test_duplicate_machine_name_is_rejected_per_business(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            CardMachine.objects.create(business=self.business, name='Stone')
        CardMachine.objects.create(business=self.other, name='Stone')


class RevenueTotalsTests(RevenueBaseTestCase):
    def test_totals_ignore_cancelled_other_business_and_other_periods(self):
        create_revenue(self.business, self.user, self.day, 'pix', Decimal('50.00'))
        create_revenue(
            self.business, self.user, self.day, 'credito', Decimal('100.00'), machine=self.machine
        )
        cancelled = create_revenue(self.business, self.user, self.day, 'dinheiro', Decimal('999.00'))
        cancel_revenue(cancelled, self.user)
        create_revenue(self.other, self.other_user, self.day, 'pix', Decimal('777.00'))
        create_revenue(self.business, self.user, date(2026, 6, 1), 'pix', Decimal('5.00'))

        result = totals(self.business, date(2026, 5, 1), date(2026, 5, 31))
        self.assertEqual(result['gross'], Decimal('150.00'))
        self.assertEqual(result['fee'], Decimal('3.50'))
        self.assertEqual(result['net'], Decimal('146.50'))
        self.assertEqual(net_total(self.business, date(2026, 5, 1), date(2026, 5, 31)), Decimal('146.50'))
        self.assertEqual(totals_by_day(self.business, self.day, self.day)[self.day]['net'], Decimal('146.50'))
        by_method = {row['method']: row for row in totals_by_method(
            self.business, date(2026, 5, 1), date(2026, 5, 31)
        )}
        self.assertEqual(by_method['credito']['net'], Decimal('96.50'))
        self.assertEqual(by_method['dinheiro']['net'], Decimal('0.00'))

    def test_empty_period_totals_are_zero(self):
        result = totals(self.business, date(2026, 1, 1), date(2026, 1, 31))
        self.assertEqual(result, {'gross': Decimal('0.00'), 'fee': Decimal('0.00'), 'net': Decimal('0.00')})

    def test_cancel_twice_is_rejected_and_history_is_preserved(self):
        revenue = create_revenue(self.business, self.user, self.day, 'pix', Decimal('10.00'))
        cancel_revenue(revenue, self.user)
        revenue.refresh_from_db()
        self.assertTrue(revenue.is_cancelled)
        self.assertEqual(revenue.cancelled_by, self.user)
        self.assertIsNotNone(revenue.cancelled_at)
        with self.assertRaises(ValidationError):
            cancel_revenue(revenue, self.user)
        self.assertTrue(Revenue.objects.filter(pk=revenue.pk).exists())


class RevenueViewTests(RevenueBaseTestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def _post(self, **overrides):
        data = {'date': self.day.isoformat(), 'method': 'pix', 'gross_amount': '25.00'}
        data.update(overrides)
        return self.client.post(reverse('revenues:revenue_create'), data)

    def test_requires_login(self):
        response = Client().post(reverse('revenues:revenue_create'), {})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_csrf_is_enforced(self):
        client = Client(enforce_csrf_checks=True)
        client.login(username='gerente', password='senha12345')
        response = client.post(reverse('revenues:revenue_create'), {
            'date': self.day.isoformat(), 'method': 'pix', 'gross_amount': '25.00',
        })
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Revenue.objects.exists())

    def test_create_card_revenue_via_view(self):
        response = self._post(method='credito', gross_amount='100.00', machine=self.machine.pk)
        self.assertEqual(response.status_code, 302)
        revenue = Revenue.objects.get()
        self.assertEqual(revenue.business, self.business)
        self.assertEqual(revenue.created_by, self.user)
        self.assertEqual(revenue.net_amount, Decimal('96.50'))

    def test_card_without_machine_is_rejected_by_view(self):
        self._post(method='debito')
        self.assertFalse(Revenue.objects.exists())

    def test_machine_from_other_business_is_rejected_by_view(self):
        self._post(method='debito', machine=self.other_machine.pk)
        self.assertFalse(Revenue.objects.exists())

    def test_business_id_sent_by_browser_is_ignored(self):
        self._post(business=self.other.pk, business_id=self.other.pk)
        self.assertEqual(Revenue.objects.get().business, self.business)

    def test_dashboard_lists_only_own_business_revenues(self):
        create_revenue(self.business, self.user, self.day, 'pix', Decimal('11.11'))
        create_revenue(self.other, self.other_user, self.day, 'pix', Decimal('22.22'))
        response = self.client.get(
            reverse('revenues:dashboard'), {'year': 2026, 'month': 5}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['month_totals']['net'], Decimal('11.11'))
        self.assertContains(response, '11,11')
        self.assertNotContains(response, '22,22')

    def test_cancel_view_cancels_own_revenue_and_blocks_other_business(self):
        own = create_revenue(self.business, self.user, self.day, 'pix', Decimal('10.00'))
        foreign = create_revenue(self.other, self.other_user, self.day, 'pix', Decimal('10.00'))
        response = self.client.post(reverse('revenues:revenue_cancel', args=[own.pk]))
        self.assertEqual(response.status_code, 302)
        own.refresh_from_db()
        self.assertTrue(own.is_cancelled)
        response = self.client.post(reverse('revenues:revenue_cancel', args=[foreign.pk]))
        self.assertEqual(response.status_code, 404)
        foreign.refresh_from_db()
        self.assertFalse(foreign.is_cancelled)

    def test_delete_active_revenue_cancels_and_excludes_from_totals(self):
        active = create_revenue(self.business, self.user, self.day, 'pix', Decimal('10.00'))
        month = (date(2026, 5, 1), date(2026, 5, 31))
        self.assertEqual(totals(self.business, *month)['net'], Decimal('10.00'))
        response = self.client.post(reverse('revenues:revenue_delete', args=[active.pk]))
        self.assertEqual(response.status_code, 302)
        active.refresh_from_db()
        self.assertTrue(active.is_cancelled)
        self.assertIsNotNone(active.deleted_at)
        self.assertEqual(active.deleted_by, self.user)
        self.assertEqual(active.cancelled_by, self.user)
        self.assertTrue(Revenue.objects.filter(pk=active.pk).exists())
        self.assertEqual(totals(self.business, *month)['net'], Decimal('0.00'))
        # Não pode excluir duas vezes.
        response = self.client.post(reverse('revenues:revenue_delete', args=[active.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Revenue.objects.get(pk=active.pk).deleted_at, active.deleted_at)

    def test_delete_blocks_other_business_and_get(self):
        foreign = create_revenue(self.other, self.other_user, self.day, 'pix', Decimal('10.00'))
        cancel_revenue(foreign, self.other_user)
        response = self.client.post(reverse('revenues:revenue_delete', args=[foreign.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Revenue.objects.filter(pk=foreign.pk).exists())
        own = create_revenue(self.business, self.user, self.day, 'pix', Decimal('10.00'))
        cancel_revenue(own, self.user)
        response = self.client.get(reverse('revenues:revenue_delete', args=[own.pk]))
        self.assertEqual(response.status_code, 405)

    def test_delete_button_replaces_cancel_button(self):
        active = create_revenue(self.business, self.user, self.day, 'pix', Decimal('11.00'))
        cancelled = create_revenue(self.business, self.user, self.day, 'pix', Decimal('22.00'))
        cancel_revenue(cancelled, self.user)
        response = self.client.get(reverse('revenues:dashboard'), {'year': 2026, 'month': 5})
        self.assertContains(response, f'action="{reverse("revenues:revenue_delete", args=[cancelled.pk])}"')
        self.assertContains(response, f'action="{reverse("revenues:revenue_delete", args=[active.pk])}"')
        self.assertNotContains(response, f'action="{reverse("revenues:revenue_cancel", args=[active.pk])}"')

    def test_cancel_requires_post(self):
        own = create_revenue(self.business, self.user, self.day, 'pix', Decimal('10.00'))
        response = self.client.get(reverse('revenues:revenue_cancel', args=[own.pk]))
        self.assertEqual(response.status_code, 405)


class CardMachineViewTests(RevenueBaseTestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def test_list_shows_only_own_machines(self):
        response = self.client.get(reverse('revenues:machine_list'))
        self.assertContains(response, 'Stone')
        self.assertNotContains(response, 'Cielo')

    def test_create_machine_sets_business_from_user(self):
        response = self.client.post(reverse('revenues:machine_create'), {
            'name': 'Nova', 'debit_rate': '1.20', 'credit_rate': '3.10', 'is_active': 'on',
            'business': self.other.pk,
        })
        self.assertEqual(response.status_code, 302)
        machine = CardMachine.objects.get(name='Nova')
        self.assertEqual(machine.business, self.business)

    def test_rate_out_of_range_and_duplicate_name_are_rejected(self):
        for data in (
            {'name': 'X', 'debit_rate': '101', 'credit_rate': '1'},
            {'name': 'X', 'debit_rate': '-1', 'credit_rate': '1'},
            {'name': 'stone', 'debit_rate': '1', 'credit_rate': '1'},
        ):
            with self.subTest(data=data):
                response = self.client.post(reverse('revenues:machine_create'), data)
                self.assertEqual(response.status_code, 200)
        self.assertEqual(CardMachine.objects.filter(business=self.business).count(), 1)

    def test_cannot_edit_or_toggle_other_business_machine(self):
        url = reverse('revenues:machine_update', args=[self.other_machine.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        toggle = reverse('revenues:machine_toggle_active', args=[self.other_machine.pk])
        self.assertEqual(self.client.post(toggle).status_code, 404)
        self.other_machine.refresh_from_db()
        self.assertTrue(self.other_machine.is_active)

    def test_toggle_active_and_update_keep_old_revenue_rate(self):
        revenue = create_revenue(
            self.business, self.user, self.day, 'credito', Decimal('100.00'), machine=self.machine
        )
        self.client.post(reverse('revenues:machine_update', args=[self.machine.pk]), {
            'name': 'Stone', 'debit_rate': '2.00', 'credit_rate': '9.00', 'is_active': 'on',
        })
        revenue.refresh_from_db()
        self.assertEqual(revenue.net_amount, Decimal('96.50'))
        self.client.post(reverse('revenues:machine_toggle_active', args=[self.machine.pk]))
        self.machine.refresh_from_db()
        self.assertFalse(self.machine.is_active)


from apps.payables.models import Payable  # noqa: E402
from .series_services import cancel_scheduled, create_single_scheduled, receive_scheduled  # noqa: E402
from .services import month_balance, pending_revenue_totals  # noqa: E402


class MonthBalanceTests(RevenueBaseTestCase):
    """Saldo = líquido recebido + líquido a receber (previsto) - gastos."""

    def setUp(self):
        super().setUp()
        self.start, self.end = date(2026, 5, 1), date(2026, 5, 31)

    def _payable(self, business, user, amount):
        return Payable.objects.create(
            business=business, description='Conta', original_amount=Decimal(amount),
            due_date=self.day, created_by=user,
        )

    def test_balance_sums_received_pending_and_subtracts_expenses(self):
        create_revenue(self.business, self.user, self.day, 'pix', Decimal('100.00'))
        create_revenue(
            self.business, self.user, self.day, 'credito', Decimal('200.00'),
            machine=self.machine, is_received=False,
        )  # taxa 3,50% -> líquido 193,00
        create_single_scheduled(self.business, self.user, 'Prevista', Decimal('50.00'), self.day)
        cancelled = create_single_scheduled(
            self.business, self.user, 'Cancelada', Decimal('999.00'), self.day
        )
        cancel_scheduled(cancelled)
        self._payable(self.business, self.user, '60.00')

        result = month_balance(self.business, self.start, self.end)
        self.assertEqual(result['received']['net'], Decimal('100.00'))
        self.assertEqual(result['pending']['net'], Decimal('243.00'))
        self.assertEqual(result['expenses_total'], Decimal('60.00'))
        self.assertEqual(result['balance'], Decimal('283.00'))

    def test_received_scheduled_is_not_counted_twice(self):
        scheduled = create_single_scheduled(
            self.business, self.user, 'Prevista', Decimal('80.00'), self.day
        )
        self.assertEqual(
            pending_revenue_totals(self.business, self.start, self.end)['net'], Decimal('80.00')
        )
        receive_scheduled(scheduled, self.user, 'pix', received_date=self.day)
        result = month_balance(self.business, self.start, self.end)
        self.assertEqual(result['pending']['net'], Decimal('0.00'))
        self.assertEqual(result['received']['net'], Decimal('80.00'))
        self.assertEqual(result['balance'], Decimal('80.00'))

    def test_balance_ignores_deleted_cancelled_and_other_business(self):
        create_single_scheduled(self.other, self.other_user, 'Outra', Decimal('500.00'), self.day)
        self._payable(self.other, self.other_user, '70.00')
        deleted = create_revenue(
            self.business, self.user, self.day, 'pix', Decimal('30.00'), is_received=False
        )
        cancel_revenue(deleted, self.user)
        result = month_balance(self.business, self.start, self.end)
        self.assertEqual(result['balance'], Decimal('0.00'))

    def test_pending_revenue_does_not_change_received_totals(self):
        create_single_scheduled(self.business, self.user, 'Prevista', Decimal('50.00'), self.day)
        self.assertEqual(totals(self.business, self.start, self.end)['net'], Decimal('0.00'))

    def test_dashboard_shows_balance_for_manager_but_not_operator(self):
        from django.contrib.auth.models import Group
        from apps.businesses.services import OPERATOR_GROUP_NAME

        create_single_scheduled(self.business, self.user, 'Prevista', Decimal('50.00'), self.day)
        client = Client()
        client.login(username='gerente', password='senha12345')
        response = client.get(reverse('revenues:dashboard'), {'year': 2026, 'month': 5})
        self.assertEqual(response.context['balance_summary']['balance'], Decimal('50.00'))
        self.assertContains(response, 'Saldo do mês')

        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        response = client.get(reverse('revenues:dashboard'), {'year': 2026, 'month': 5})
        self.assertNotContains(response, 'Saldo do mês')


class RevenueUpdateTests(RevenueBaseTestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def _data(self, **overrides):
        data = {
            'date': self.day.isoformat(), 'method': 'credito', 'machine': self.machine.pk,
            'gross_amount': '200.00', 'description': 'Editada',
        }
        data.update(overrides)
        return data

    def test_edit_keeps_original_rate_when_method_and_machine_unchanged(self):
        revenue = create_revenue(
            self.business, self.user, self.day, 'credito', Decimal('100.00'), machine=self.machine
        )
        self.machine.credit_rate = Decimal('9.00')
        self.machine.save()
        response = self.client.post(
            reverse('revenues:revenue_update', args=[revenue.pk]), self._data()
        )
        self.assertEqual(response.status_code, 302)
        revenue.refresh_from_db()
        self.assertEqual(revenue.gross_amount, Decimal('200.00'))
        self.assertEqual(revenue.fee_rate, Decimal('3.50'))
        self.assertEqual(revenue.fee_amount, Decimal('7.00'))
        self.assertEqual(revenue.net_amount, Decimal('193.00'))
        self.assertEqual(revenue.description, 'Editada')

    def test_edit_to_cash_clears_fee_and_machine(self):
        revenue = create_revenue(
            self.business, self.user, self.day, 'credito', Decimal('100.00'), machine=self.machine
        )
        self.client.post(
            reverse('revenues:revenue_update', args=[revenue.pk]),
            self._data(method='dinheiro', machine=''),
        )
        revenue.refresh_from_db()
        self.assertEqual(revenue.method, 'dinheiro')
        self.assertIsNone(revenue.machine)
        self.assertEqual(revenue.fee_amount, Decimal('0.00'))
        self.assertEqual(revenue.net_amount, Decimal('200.00'))

    def test_edit_pending_revenue_keeps_it_pending(self):
        revenue = create_revenue(
            self.business, self.user, self.day, 'pix', Decimal('50.00'), is_received=False
        )
        self.client.post(
            reverse('revenues:revenue_update', args=[revenue.pk]),
            self._data(method='pix', machine='', gross_amount='60.00'),
        )
        revenue.refresh_from_db()
        self.assertFalse(revenue.is_received)
        self.assertEqual(revenue.gross_amount, Decimal('60.00'))

    def test_cancelled_revenue_cannot_be_edited(self):
        revenue = create_revenue(self.business, self.user, self.day, 'pix', Decimal('50.00'))
        cancel_revenue(revenue, self.user)
        self.client.post(
            reverse('revenues:revenue_update', args=[revenue.pk]),
            self._data(method='pix', machine='', gross_amount='99.00'),
        )
        revenue.refresh_from_db()
        self.assertEqual(revenue.gross_amount, Decimal('50.00'))

    def test_other_business_cannot_edit(self):
        foreign = create_revenue(self.other, self.other_user, self.day, 'pix', Decimal('50.00'))
        response = self.client.post(
            reverse('revenues:revenue_update', args=[foreign.pk]),
            self._data(method='pix', machine='', gross_amount='99.00'),
        )
        self.assertEqual(response.status_code, 404)
        foreign.refresh_from_db()
        self.assertEqual(foreign.gross_amount, Decimal('50.00'))

    def test_machine_from_other_business_is_rejected(self):
        revenue = create_revenue(self.business, self.user, self.day, 'pix', Decimal('50.00'))
        self.client.post(
            reverse('revenues:revenue_update', args=[revenue.pk]),
            self._data(method='debito', machine=self.other_machine.pk),
        )
        revenue.refresh_from_db()
        self.assertEqual(revenue.method, 'pix')

    def test_operator_cannot_edit_and_csrf_is_enforced(self):
        from django.contrib.auth.models import Group
        from apps.businesses.services import OPERATOR_GROUP_NAME

        revenue = create_revenue(self.business, self.user, self.day, 'pix', Decimal('50.00'))
        url = reverse('revenues:revenue_update', args=[revenue.pk])
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.login(username='gerente', password='senha12345')
        self.assertEqual(csrf_client.post(url, self._data()).status_code, 403)
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.assertEqual(self.client.post(url, self._data()).status_code, 403)
        revenue.refresh_from_db()
        self.assertEqual(revenue.gross_amount, Decimal('50.00'))

    def test_edit_button_shown_for_active_but_not_cancelled(self):
        active = create_revenue(self.business, self.user, self.day, 'pix', Decimal('11.00'))
        cancelled = create_revenue(self.business, self.user, self.day, 'pix', Decimal('22.00'))
        cancel_revenue(cancelled, self.user)
        response = self.client.get(reverse('revenues:dashboard'), {'year': 2026, 'month': 5})
        self.assertContains(
            response, f'action="{reverse("revenues:revenue_update", args=[active.pk])}"'
        )
        self.assertNotContains(
            response, f'action="{reverse("revenues:revenue_update", args=[cancelled.pk])}"'
        )


class DashboardOrderingTests(RevenueBaseTestCase):
    def test_days_and_entries_are_listed_in_ascending_order(self):
        client = Client()
        client.login(username='gerente', password='senha12345')
        create_revenue(self.business, self.user, date(2026, 5, 20), 'pix', Decimal('20.00'))
        create_revenue(self.business, self.user, date(2026, 5, 1), 'pix', Decimal('1.00'))
        create_revenue(self.business, self.user, date(2026, 5, 31), 'pix', Decimal('31.00'))
        first = create_revenue(self.business, self.user, date(2026, 5, 10), 'pix', Decimal('10.00'))
        second = create_revenue(self.business, self.user, date(2026, 5, 10), 'pix', Decimal('11.00'))

        response = client.get(reverse('revenues:dashboard'), {'year': 2026, 'month': 5})
        days = [group['date'].day for group in response.context['groups']]
        self.assertEqual(days, [1, 10, 20, 31])
        day_10 = next(g for g in response.context['groups'] if g['date'].day == 10)
        self.assertEqual([r.pk for r in day_10['revenues']], [first.pk, second.pk])
