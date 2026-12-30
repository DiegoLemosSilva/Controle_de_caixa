from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.generic import DetailView, ListView, TemplateView

from apps.businesses.mixins import BusinessRequiredMixin
from apps.customers.models import Customer
from apps.customers.services import credit_balances, projected_credit

from .forms import ReceivableCreateForm, ReceivablePaymentForm, ReceivableQuickForm
from .models import Receivable, ReceivablePayment
from .services import create_receivable, register_customer_payment


def _warn_if_over_credit_limit(request, customer, business):
    """Avisa (sem bloquear) quando o fiado ultrapassa o limite do cliente."""
    limit = customer.credit_limit
    if limit is not None and projected_credit(customer, credit_balances(business)) > limit:
        messages.warning(
            request,
            f'O limite de fiado de {customer.name} foi ultrapassado '
            f'(limite: R$ {limit}). O lançamento foi registrado.',
        )


class FiadoListView(BusinessRequiredMixin, ListView):
    """Fiados: saldo em aberto de cada cliente."""

    template_name = 'receivables/fiado_list.html'
    context_object_name = 'customers'
    paginate_by = 50

    def get_queryset(self):
        queryset = Customer.objects.filter(business=self.business).order_by('name', 'pk')
        query = self.request.GET.get('q', '').strip()
        return queryset.filter(name__icontains=query) if query else queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        balances = credit_balances(self.business)
        context['query'] = self.request.GET.get('q', '').strip()
        context['total_open_credit'] = sum(
            (value['open_balance'] for value in balances.values()), Decimal('0.00')
        )
        for customer in context['customers']:
            customer.list_balance = balances.get(customer.pk, {}).get(
                'open_balance', Decimal('0.00')
            )
            customer.over_credit_limit = (
                customer.credit_limit is not None
                and customer.list_balance > customer.credit_limit
            )
        return context


class FiadoQuickCreateView(BusinessRequiredMixin, TemplateView):
    """Lançar fiado escolhendo o cliente."""

    template_name = 'receivables/fiado_quick_form.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form'] = kwargs.get('form') or ReceivableQuickForm(business=self.business)
        return context

    def post(self, request, *args, **kwargs):
        form = ReceivableQuickForm(request.POST, business=self.business)
        if not form.is_valid():
            messages.error(request, 'Dados do fiado inválidos. Revise o formulário.')
            return self.render_to_response(self.get_context_data(form=form))
        customer = form.cleaned_data['customer']
        try:
            create_receivable(
                self.business, customer,
                form.cleaned_data['amount'], form.cleaned_data['date'],
                form.cleaned_data['description'],
            )
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
            return self.render_to_response(self.get_context_data(form=form))
        messages.success(request, f'Fiado lançado para {customer.name}.')
        _warn_if_over_credit_limit(request, customer, self.business)
        return redirect('receivables:fiado_account', pk=customer.pk)


class FiadoAccountView(BusinessRequiredMixin, DetailView):
    """Conta de fiado de um cliente: saldo, lançamentos, recebimentos e histórico."""

    template_name = 'receivables/fiado_account.html'
    context_object_name = 'customer'

    def get_queryset(self):
        return Customer.objects.filter(business=self.business)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        receivables = self.object.receivables.exclude(
            status=Receivable.STATUS_CANCELLED
        ).order_by('-created_at')
        context['receivables'] = receivables
        context['payment_form'] = ReceivablePaymentForm()
        context['receivable_form'] = ReceivableCreateForm()
        context['open_balance'] = self.object.open_balance()
        context['has_open_receivable'] = receivables.filter(
            status=Receivable.STATUS_OPEN
        ).exists()

        history = []
        for receivable in receivables:
            history.append({'type': 'purchase', 'date': receivable.created_at,
                            'receivable': receivable})
            for payment in receivable.payments.exclude(
                status=ReceivablePayment.STATUS_CANCELLED
            ):
                history.append({'type': 'payment', 'date': payment.paid_at,
                                'receivable': receivable, 'payment': payment})
        history.sort(key=lambda entry: entry['date'], reverse=True)
        context['history'] = history
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()

        if 'add_receivable' in request.POST:
            receivable_form = ReceivableCreateForm(request.POST)
            if receivable_form.is_valid():
                try:
                    create_receivable(
                        self.business, self.object,
                        receivable_form.cleaned_data['amount'],
                        receivable_form.cleaned_data['date'],
                        receivable_form.cleaned_data['description'],
                    )
                    messages.success(request, 'Fiado lançado com sucesso.')
                    _warn_if_over_credit_limit(request, self.object, self.business)
                except ValidationError as exc:
                    messages.error(request, ' '.join(exc.messages))
            else:
                messages.error(request, 'Dados do fiado inválidos.')
            return self.get(request, *args, **kwargs)

        form = ReceivablePaymentForm(request.POST)
        if form.is_valid():
            paid_at = timezone.make_aware(
                timezone.datetime.combine(form.cleaned_data['paid_at'], timezone.now().time())
            )
            try:
                register_customer_payment(
                    self.object, request.user,
                    form.cleaned_data['amount'], form.cleaned_data['method'], paid_at,
                )
                messages.success(request, 'Recebimento registrado com sucesso.')
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
        else:
            messages.error(request, 'Dados de pagamento inválidos.')

        return self.get(request, *args, **kwargs)
