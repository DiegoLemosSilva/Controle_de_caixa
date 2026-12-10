from decimal import Decimal

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.urls import reverse_lazy
from django.utils import timezone
from django.shortcuts import redirect
from django.views.generic import CreateView, DetailView, ListView, TemplateView, UpdateView

from apps.businesses.mixins import BusinessRequiredMixin
from apps.core.constants import PAYMENT_METHOD_CHOICES
from apps.receivables.models import Receivable, ReceivablePayment
from apps.receivables.services import create_receivable, register_customer_payment

from .forms import CustomerForm
from .models import Customer
from .services import credit_balances, projected_credit


class ReceivablePaymentForm(forms.Form):
    """
    Formulário de recebimento de fiado: o operador informa apenas o
    valor, a forma de pagamento e a data do recebimento. A distribuição
    entre as dívidas em aberto do cliente é feita automaticamente pelo
    sistema (FIFO), sem exigir que o operador escolha qual venda está
    sendo quitada.
    """

    paid_at = forms.DateField(
        label='Data do recebimento',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        initial=timezone.localdate,
    )
    amount = forms.DecimalField(
        label='Valor',
        max_digits=12, decimal_places=2,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
    )
    method = forms.ChoiceField(
        label='Forma de pagamento',
        choices=PAYMENT_METHOD_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )


class ReceivableCreateForm(forms.Form):
    """Lançamento direto de fiado: data, valor e descrição."""

    date = forms.DateField(
        label='Data do fiado',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        initial=timezone.localdate,
    )
    amount = forms.DecimalField(
        label='Valor',
        max_digits=12, decimal_places=2, min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
    )
    description = forms.CharField(
        label='Descrição',
        max_length=255, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex.: compras do dia 10'}),
    )


def _warn_if_over_credit_limit(request, customer, business):
    """Avisa (sem bloquear) quando o fiado ultrapassa o limite do cliente."""
    limit = customer.credit_limit
    if limit is not None and projected_credit(customer, credit_balances(business)) > limit:
        messages.warning(
            request,
            f'O limite de fiado de {customer.name} foi ultrapassado '
            f'(limite: R$ {limit}). O lançamento foi registrado.',
        )


class ReceivableQuickForm(ReceivableCreateForm):
    """Lançamento rápido de fiado: escolhe o cliente (ativo, da própria empresa)."""

    field_order = ['customer', 'date', 'amount', 'description']

    customer = forms.ModelChoiceField(
        label='Cliente',
        queryset=Customer.objects.none(),
        empty_label='Selecione o cliente',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['customer'].queryset = Customer.objects.filter(
            business=business, is_active=True
        ).order_by('name')


class ReceivableQuickCreateView(BusinessRequiredMixin, TemplateView):
    """Tela de atalho para lançar fiado escolhendo o cliente."""

    template_name = 'customers/receivable_quick_form.html'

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
                self.business,
                customer,
                form.cleaned_data['amount'],
                form.cleaned_data['date'],
                form.cleaned_data['description'],
            )
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
            return self.render_to_response(self.get_context_data(form=form))
        messages.success(request, f'Fiado lançado para {customer.name}.')
        _warn_if_over_credit_limit(request, customer, self.business)
        return redirect('customers:customer_detail', pk=customer.pk)


class CustomerListView(BusinessRequiredMixin, ListView):
    template_name = 'customers/customer_list.html'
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


class CustomerCreateView(BusinessRequiredMixin, CreateView):
    template_name = 'customers/customer_form.html'
    form_class = CustomerForm
    success_url = reverse_lazy('customers:customer_list')

    def form_valid(self, form):
        form.instance.business = self.business
        messages.success(self.request, 'Cliente cadastrado com sucesso.')
        return super().form_valid(form)


class CustomerUpdateView(BusinessRequiredMixin, UpdateView):
    template_name = 'customers/customer_form.html'
    form_class = CustomerForm
    success_url = reverse_lazy('customers:customer_list')

    def get_queryset(self):
        return Customer.objects.filter(business=self.business)

    def form_valid(self, form):
        messages.success(self.request, 'Cliente atualizado com sucesso.')
        return super().form_valid(form)


class CustomerDetailView(BusinessRequiredMixin, DetailView):
    template_name = 'customers/customer_detail.html'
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

        # Histórico combinado de compras (fiado) e pagamentos, do mais
        # recente para o mais antigo, para dar visão completa da conta
        # do cliente em uma única linha do tempo.
        history = []
        for receivable in receivables:
            history.append({
                'type': 'purchase',
                'date': receivable.created_at,
                'receivable': receivable,
            })
            for payment in receivable.payments.exclude(
                status=ReceivablePayment.STATUS_CANCELLED
            ):
                history.append({
                    'type': 'payment',
                    'date': payment.paid_at,
                    'receivable': receivable,
                    'payment': payment,
                })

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
                        self.business,
                        self.object,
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
                    self.object,
                    request.user,
                    form.cleaned_data['amount'],
                    form.cleaned_data['method'],
                    paid_at,
                )
                messages.success(request, 'Recebimento registrado com sucesso.')
            except ValidationError as exc:
                messages.error(request, str(exc.message) if hasattr(exc, 'message') else str(exc))
        else:
            messages.error(request, 'Dados de pagamento inválidos.')

        return self.get(request, *args, **kwargs)
