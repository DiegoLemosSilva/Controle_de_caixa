import calendar
from datetime import date
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, TemplateView, UpdateView

from apps.businesses.mixins import BusinessRequiredMixin

from .forms import (
    CardMachineForm,
    RevenueForm,
    RevenueSeriesUpdateForm,
    ScheduledReceiveForm,
    ScheduledRevenueCreateForm,
    ScheduledRevenueUpdateForm,
)
from .models import CardMachine, Revenue, RevenueSeries, ScheduledRevenue
from .series_services import (
    cancel_future_occurrences,
    cancel_scheduled,
    create_series,
    create_single_scheduled,
    delete_scheduled,
    ensure_series_occurrences,
    receive_scheduled,
    undo_received,
    update_scheduled,
    update_series_and_future_occurrences,
)
from .services import (
    cancel_revenue,
    create_revenue,
    delete_revenue,
    totals,
    totals_by_day,
    totals_by_method,
)

MONTH_NAMES_PT = [
    '', 'Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
    'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro',
]


def _error_message(exc):
    if hasattr(exc, 'messages') and exc.messages:
        return ' '.join(exc.messages)
    return str(exc)


class RevenueDashboardView(BusinessRequiredMixin, TemplateView):
    """Receitas do mês: lançamento rápido, lista por dia e totais."""

    template_name = 'revenues/revenue_list.html'
    operator_allowed = True

    def get_year_month(self):
        today = timezone.localdate()
        try:
            year = int(self.request.GET.get('year', today.year))
            month = int(self.request.GET.get('month', today.month))
        except (TypeError, ValueError):
            return today.year, today.month
        index = year * 12 + (month - 1)
        year, month = divmod(index, 12)
        if not 1 <= year <= 9998:
            return today.year, today.month
        return year, month + 1

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        year, month = self.get_year_month()
        first = date(year, month, 1)
        last = date(year, month, calendar.monthrange(year, month)[1])

        revenues = list(
            Revenue.objects.filter(business=self.business, date__gte=first, date__lte=last)
            .select_related('machine', 'created_by')
            .order_by('-date', '-created_at')
        )
        day_totals = totals_by_day(self.business, first, last)
        groups = []
        for revenue in revenues:
            if not groups or groups[-1]['date'] != revenue.date:
                groups.append({
                    'date': revenue.date,
                    'totals': day_totals.get(revenue.date, {'gross': 0, 'fee': 0, 'net': 0}),
                    'revenues': [],
                })
            groups[-1]['revenues'].append(revenue)

        previous_year, previous_month = divmod(year * 12 + (month - 1) - 1, 12)
        next_year, next_month = divmod(year * 12 + (month - 1) + 1, 12)

        selected_date = self.request.GET.get('date')
        form = kwargs.get('form')
        if form is None:
            initial = {}
            if selected_date:
                initial['date'] = selected_date
            form = RevenueForm(business=self.business, initial=initial)

        active_machines = CardMachine.objects.filter(business=self.business, is_active=True)
        context.update({
            'form': form,
            'year': year,
            'month': month,
            'month_label': MONTH_NAMES_PT[month],
            'previous_year': previous_year,
            'previous_month': previous_month + 1,
            'next_year': next_year,
            'next_month': next_month + 1,
            'groups': groups,
            'month_totals': totals(self.business, first, last),
            'method_totals': totals_by_method(self.business, first, last),
            'machines_rates': {
                str(machine.pk): {
                    'debito': str(machine.debit_rate),
                    'credito': str(machine.credit_rate),
                }
                for machine in active_machines
            },
            'has_machines': active_machines.exists(),
        })
        return context


class RevenueCreateView(BusinessRequiredMixin, View):
    operator_allowed = True

    def post(self, request):
        form = RevenueForm(request.POST, business=self.business)
        if form.is_valid():
            data = form.cleaned_data
            try:
                revenue = create_revenue(
                    self.business,
                    request.user,
                    data['date'],
                    data['method'],
                    data['gross_amount'],
                    machine=data['machine'],
                    description=data['description'],
                )
            except ValidationError as exc:
                messages.error(request, _error_message(exc))
            else:
                messages.success(
                    request,
                    f'Receita lançada: bruto R$ {revenue.gross_amount}, '
                    f'taxa R$ {revenue.fee_amount}, líquido R$ {revenue.net_amount}.',
                )
                return redirect(
                    f"{reverse('revenues:dashboard')}"
                    f"?year={revenue.date.year}&month={revenue.date.month}&date={revenue.date:%Y-%m-%d}"
                )
        else:
            messages.error(request, 'Dados inválidos. Revise o formulário.')
        today = timezone.localdate()
        return redirect(f"{reverse('revenues:dashboard')}?year={today.year}&month={today.month}")


class RevenueCancelView(BusinessRequiredMixin, View):
    def post(self, request, pk):
        revenue = get_object_or_404(Revenue, pk=pk, business=self.business)
        try:
            cancel_revenue(revenue, request.user)
            messages.success(request, 'Receita cancelada. O histórico foi preservado.')
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
        return redirect(
            f"{reverse('revenues:dashboard')}?year={revenue.date.year}&month={revenue.date.month}"
        )


class RevenueDeleteView(BusinessRequiredMixin, View):
    """Exclui definitivamente uma receita já cancelada."""

    def post(self, request, pk):
        revenue = get_object_or_404(Revenue, pk=pk, business=self.business)
        try:
            delete_revenue(revenue)
            messages.success(request, 'Receita excluída.')
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
        return redirect(
            f"{reverse('revenues:dashboard')}?year={revenue.date.year}&month={revenue.date.month}"
        )


class CardMachineListView(BusinessRequiredMixin, ListView):
    template_name = 'revenues/machine_list.html'
    context_object_name = 'machines'

    def get_queryset(self):
        return CardMachine.objects.filter(business=self.business).order_by('name')


class CardMachineFormMixin:
    template_name = 'revenues/machine_form.html'
    form_class = CardMachineForm
    success_url = reverse_lazy('revenues:machine_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['business'] = self.business
        return kwargs


class CardMachineCreateView(CardMachineFormMixin, BusinessRequiredMixin, CreateView):
    def form_valid(self, form):
        form.instance.business = self.business
        messages.success(self.request, 'Maquininha cadastrada com sucesso.')
        return super().form_valid(form)


class CardMachineUpdateView(CardMachineFormMixin, BusinessRequiredMixin, UpdateView):
    def get_queryset(self):
        return CardMachine.objects.filter(business=self.business)

    def form_valid(self, form):
        messages.success(
            self.request,
            'Maquininha atualizada. Receitas já lançadas mantêm a taxa da época.',
        )
        return super().form_valid(form)


class CardMachineToggleActiveView(BusinessRequiredMixin, View):
    def post(self, request, pk):
        machine = get_object_or_404(CardMachine, pk=pk, business=self.business)
        machine.is_active = not machine.is_active
        machine.save(update_fields=['is_active', 'updated_at'])
        state = 'ativada' if machine.is_active else 'inativada'
        messages.success(request, f'Maquininha "{machine.name}" {state} com sucesso.')
        return redirect('revenues:machine_list')


# --- Receitas a receber (fixas, semanais, parceladas e avulsas) ----------

def _machines_rates(business):
    return {
        str(machine.pk): {
            'debito': str(machine.debit_rate),
            'credito': str(machine.credit_rate),
        }
        for machine in CardMachine.objects.filter(business=business, is_active=True)
    }


class ScheduledListView(BusinessRequiredMixin, TemplateView):
    """Receitas previstas do mês. Não entram em nenhum total até serem recebidas."""

    template_name = 'revenues/scheduled_list.html'
    operator_allowed = True

    def get(self, request, *args, **kwargs):
        ensure_series_occurrences(self.business, request.user)
        return super().get(request, *args, **kwargs)

    def get_year_month(self):
        today = timezone.localdate()
        try:
            year = int(self.request.GET.get('year', today.year))
            month = int(self.request.GET.get('month', today.month))
        except (TypeError, ValueError):
            return today.year, today.month
        year, month_index = divmod(year * 12 + (month - 1), 12)
        if not 1 <= year <= 9998:
            return today.year, today.month
        return year, month_index + 1

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        year, month = self.get_year_month()
        first = date(year, month, 1)
        last = date(year, month, calendar.monthrange(year, month)[1])
        today = timezone.localdate()

        base = ScheduledRevenue.objects.filter(business=self.business).select_related('series')
        items = list(
            base.filter(due_date__gte=first, due_date__lte=last).order_by('due_date', 'id')
        )
        overdue = list(
            base.filter(status=ScheduledRevenue.STATUS_PENDING, due_date__lt=today)
            .exclude(due_date__gte=first, due_date__lte=last)
            .order_by('due_date')
        )
        pending_total = sum(
            (i.expected_amount for i in items if i.status == ScheduledRevenue.STATUS_PENDING),
            Decimal('0.00'),
        )
        received_total = sum(
            (i.expected_amount for i in items if i.status == ScheduledRevenue.STATUS_RECEIVED),
            Decimal('0.00'),
        )

        previous_year, previous_month = divmod(year * 12 + (month - 1) - 1, 12)
        next_year, next_month = divmod(year * 12 + (month - 1) + 1, 12)
        context.update({
            'year': year,
            'month': month,
            'month_label': MONTH_NAMES_PT[month],
            'previous_year': previous_year,
            'previous_month': previous_month + 1,
            'next_year': next_year,
            'next_month': next_month + 1,
            'items': items,
            'overdue_items': overdue,
            'pending_total': pending_total,
            'received_total': received_total,
        })
        return context


class ScheduledCreateView(BusinessRequiredMixin, View):
    template_name = 'revenues/scheduled_form.html'

    def get(self, request):
        form = ScheduledRevenueCreateForm(initial={'due_date': timezone.localdate()})
        return render(request, self.template_name, {'form': form})

    def post(self, request):
        form = ScheduledRevenueCreateForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {'form': form})

        data = form.cleaned_data
        mode = data['mode']
        try:
            if mode == ScheduledRevenueCreateForm.MODE_SINGLE:
                create_single_scheduled(
                    self.business, request.user, data['description'],
                    data['amount'], data['due_date'],
                )
                messages.success(request, 'Receita a receber cadastrada com sucesso.')
            else:
                kind_map = {
                    ScheduledRevenueCreateForm.MODE_FIXED: RevenueSeries.KIND_FIXED,
                    ScheduledRevenueCreateForm.MODE_WEEKLY: RevenueSeries.KIND_WEEKLY,
                    ScheduledRevenueCreateForm.MODE_INSTALLMENT: RevenueSeries.KIND_INSTALLMENT,
                }
                weekday = data.get('weekday')
                create_series(
                    self.business, request.user, kind_map[mode], data['description'],
                    data['amount'], data['due_date'],
                    day_of_month=data.get('day_of_month'),
                    weekday=int(weekday) if weekday not in (None, '') else None,
                    total_installments=data.get('total_installments'),
                )
                messages.success(request, 'Receita recorrente criada com sucesso.')
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
            return render(request, self.template_name, {'form': form})
        return redirect('revenues:scheduled_list')


class ScheduledUpdateView(BusinessRequiredMixin, View):
    template_name = 'revenues/scheduled_edit.html'

    def _get(self, pk):
        return get_object_or_404(
            ScheduledRevenue.objects.select_related('series'), pk=pk, business=self.business
        )

    def get(self, request, pk):
        scheduled = self._get(pk)
        form = ScheduledRevenueUpdateForm(initial={
            'description': scheduled.description,
            'amount': scheduled.expected_amount,
            'due_date': scheduled.due_date,
        })
        return render(request, self.template_name, {'form': form, 'scheduled': scheduled})

    def post(self, request, pk):
        scheduled = self._get(pk)
        form = ScheduledRevenueUpdateForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                update_scheduled(scheduled, data['description'], data['amount'], data['due_date'])
            except ValidationError as exc:
                messages.error(request, _error_message(exc))
            else:
                messages.success(request, 'Receita a receber atualizada.')
                return redirect('revenues:scheduled_list')
        return render(request, self.template_name, {'form': form, 'scheduled': scheduled})


class ScheduledReceiveView(BusinessRequiredMixin, View):
    """Confirma o recebimento escolhendo a forma de pagamento."""

    template_name = 'revenues/scheduled_receive.html'
    operator_allowed = True

    def _get(self, pk):
        return get_object_or_404(ScheduledRevenue, pk=pk, business=self.business)

    def _render(self, request, scheduled, form):
        active = CardMachine.objects.filter(business=self.business, is_active=True)
        return render(request, self.template_name, {
            'form': form,
            'scheduled': scheduled,
            'machines_rates': _machines_rates(self.business),
            'has_machines': active.exists(),
        })

    def get(self, request, pk):
        scheduled = self._get(pk)
        if not scheduled.is_pending:
            messages.error(request, 'Esta receita prevista não está pendente.')
            return redirect('revenues:scheduled_list')
        form = ScheduledReceiveForm(
            business=self.business,
            initial={'gross_amount': scheduled.expected_amount, 'date': timezone.localdate()},
        )
        return self._render(request, scheduled, form)

    def post(self, request, pk):
        scheduled = self._get(pk)
        form = ScheduledReceiveForm(request.POST, business=self.business)
        if not form.is_valid():
            return self._render(request, scheduled, form)
        data = form.cleaned_data
        try:
            revenue = receive_scheduled(
                scheduled,
                request.user,
                data['method'],
                received_date=data['date'],
                machine=data['machine'],
                gross_amount=data['gross_amount'],
            )
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
            return self._render(request, scheduled, form)
        messages.success(
            request,
            f'Recebimento confirmado: bruto R$ {revenue.gross_amount}, '
            f'taxa R$ {revenue.fee_amount}, líquido R$ {revenue.net_amount}.',
        )
        return redirect('revenues:scheduled_list')


class ScheduledUndoReceiveView(BusinessRequiredMixin, View):
    """Desfaz um recebimento: a receita real é cancelada e a previsão volta a pendente."""

    def post(self, request, pk):
        scheduled = get_object_or_404(ScheduledRevenue, pk=pk, business=self.business)
        try:
            undo_received(scheduled, request.user)
            messages.success(request, 'Recebimento desfeito. A receita foi cancelada no histórico.')
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
        return redirect('revenues:scheduled_list')


class ScheduledCancelView(BusinessRequiredMixin, View):
    def post(self, request, pk):
        scheduled = get_object_or_404(ScheduledRevenue, pk=pk, business=self.business)
        try:
            cancel_scheduled(scheduled)
            messages.success(request, 'Receita a receber cancelada.')
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
        return redirect('revenues:scheduled_list')


class ScheduledDeleteView(BusinessRequiredMixin, View):
    def post(self, request, pk):
        scheduled = get_object_or_404(ScheduledRevenue, pk=pk, business=self.business)
        try:
            delete_scheduled(scheduled)
            messages.success(request, 'Receita a receber excluída.')
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
        return redirect('revenues:scheduled_list')


class ScheduledSeriesDetailView(BusinessRequiredMixin, DetailView):
    """Mostra todas as previsões de uma série e permite editar o molde."""

    template_name = 'revenues/scheduled_series_detail.html'
    context_object_name = 'series'

    def get_queryset(self):
        return RevenueSeries.objects.filter(business=self.business)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['occurrences'] = self.object.occurrences.order_by('due_date')
        context['update_form'] = RevenueSeriesUpdateForm(initial={
            'description': self.object.description,
            'amount': self.object.amount,
        })
        return context


class ScheduledSeriesUpdateView(BusinessRequiredMixin, View):
    def post(self, request, pk):
        series = get_object_or_404(RevenueSeries, pk=pk, business=self.business)
        form = RevenueSeriesUpdateForm(request.POST)
        if form.is_valid():
            try:
                count = update_series_and_future_occurrences(
                    series, form.cleaned_data['description'], form.cleaned_data['amount']
                )
                messages.success(
                    request, f'Série atualizada. {count} previsão(ões) futura(s) ajustada(s).'
                )
            except ValidationError as exc:
                messages.error(request, _error_message(exc))
        else:
            messages.error(request, 'Dados inválidos para atualizar a série.')
        return redirect('revenues:scheduled_series_detail', pk=series.pk)


class ScheduledSeriesCancelView(BusinessRequiredMixin, View):
    def post(self, request, pk):
        series = get_object_or_404(RevenueSeries, pk=pk, business=self.business)
        count = cancel_future_occurrences(series)
        messages.success(
            request, f'Série cancelada. {count} previsão(ões) futura(s) cancelada(s).'
        )
        return redirect('revenues:scheduled_list')
