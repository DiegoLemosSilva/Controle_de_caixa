import calendar
from datetime import date

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, ListView, TemplateView, UpdateView

from apps.businesses.mixins import BusinessRequiredMixin

from .forms import CardMachineForm, RevenueForm
from .models import CardMachine, Revenue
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
