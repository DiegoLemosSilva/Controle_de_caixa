from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from apps.businesses.mixins import BusinessRequiredMixin
from apps.businesses.services import user_is_operator

from apps.revenues.models import CardMachine

from .forms import PAYMENT_ROWS, TabItemForm, TabOpenForm, TabPaymentRowForm
from .models import Tab, TabItem
from .services import add_item, cancel_tab, close_tab, open_tab, remove_item


def _error_message(exc):
    if hasattr(exc, 'messages') and exc.messages:
        return ' '.join(exc.messages)
    return str(exc)


class TabListView(BusinessRequiredMixin, View):
    """Comandas abertas e as últimas fechadas/canceladas."""

    operator_allowed = True
    template_name = 'sales/tab_list.html'

    def get(self, request):
        return self.render_list(request, TabOpenForm(business=self.business))

    def render_list(self, request, open_form):
        tabs = Tab.objects.filter(business=self.business).select_related('customer')
        open_tabs = list(tabs.filter(status=Tab.STATUS_OPEN).order_by('number'))
        return render(request, self.template_name, {
            'open_tabs': open_tabs,
            'open_total': sum((tab.total for tab in open_tabs), 0),
            'recent_tabs': tabs.exclude(status=Tab.STATUS_OPEN).order_by('-number')[:30],
            'open_form': open_form,
            'customer_names': open_form.customers,
            'has_customers': open_form.customers.exists(),
            'can_register_customer': not user_is_operator(request.user),
        })


class TabOpenView(BusinessRequiredMixin, View):
    operator_allowed = True
    template_name = TabListView.template_name

    def post(self, request):
        form = TabOpenForm(request.POST, business=self.business)
        if not form.is_valid():
            return TabListView.render_list(self, request, form)
        try:
            tab = open_tab(self.business, request.user, form.cleaned_data['customer'])
        except ValidationError as exc:
            form.add_error('customer', _error_message(exc))
            return TabListView.render_list(self, request, form)
        messages.success(request, f'Comanda #{tab.number} aberta para {tab.customer.name}.')
        return redirect('sales:tab_detail', pk=tab.pk)


class TabDetailView(BusinessRequiredMixin, View):
    operator_allowed = True
    template_name = 'sales/tab_detail.html'

    def _get_tab(self, pk):
        return get_object_or_404(Tab, pk=pk, business=self.business)

    def _payment_forms(self, data=None):
        return [
            TabPaymentRowForm(data, prefix=f'pay{i}', business=self.business)
            for i in range(PAYMENT_ROWS)
        ]

    def render_tab(self, request, tab, item_form=None, payment_forms=None):
        tab = Tab.objects.select_related('customer').get(pk=tab.pk)
        items = list(tab.items.select_related('product').order_by('created_at', 'pk'))
        active_items = [item for item in items if not item.is_removed]
        total = sum((item.subtotal for item in active_items), 0)
        return render(request, self.template_name, {
            'tab': tab,
            'items': items,
            'total': total,
            'payments': tab.payments.select_related('revenue', 'machine'),
            'item_form': item_form or TabItemForm(business=self.business),
            'payment_forms': payment_forms or self._payment_forms(),
            'machines_rates': {
                str(machine.pk): {
                    'debito': str(machine.debit_rate),
                    'credito': str(machine.credit_rate),
                }
                for machine in CardMachine.objects.filter(
                    business=self.business, is_active=True
                )
            },
            'can_cancel': not user_is_operator(request.user),
        })

    def get(self, request, pk):
        return self.render_tab(request, self._get_tab(pk))

    def post(self, request, pk):
        """Lança um item na comanda aberta."""
        tab = self._get_tab(pk)
        form = TabItemForm(request.POST, business=self.business)
        if form.is_valid():
            try:
                item = add_item(
                    self.business, request.user, tab,
                    form.cleaned_data['product'], form.cleaned_data['quantity'],
                )
            except ValidationError as exc:
                form.add_error(None, _error_message(exc))
            else:
                messages.success(request, f'{item.quantity} x {item.product_name} lançado.')
                return redirect('sales:tab_detail', pk=tab.pk)
        return self.render_tab(request, tab, item_form=form)


class TabRemoveItemView(BusinessRequiredMixin, View):
    operator_allowed = True

    def post(self, request, pk, item_pk):
        tab = get_object_or_404(Tab, pk=pk, business=self.business)
        item = get_object_or_404(TabItem, pk=item_pk, tab=tab)
        try:
            remove_item(self.business, request.user, item)
            messages.success(request, 'Item removido e estoque estornado.')
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
        return redirect('sales:tab_detail', pk=tab.pk)


class TabCloseView(BusinessRequiredMixin, View):
    operator_allowed = True

    def post(self, request, pk):
        tab = get_object_or_404(Tab, pk=pk, business=self.business)
        detail = TabDetailView()
        detail.setup(request, pk=pk)
        detail.business = self.business
        forms_list = detail._payment_forms(request.POST)
        if not all(form.is_valid() for form in forms_list):
            return detail.render_tab(request, tab, payment_forms=forms_list)
        payments = [
            {
                'method': form.cleaned_data['method'],
                'amount': form.cleaned_data['amount'],
                'machine': form.cleaned_data['machine'],
            }
            for form in forms_list if form.is_filled()
        ]
        try:
            close_tab(self.business, request.user, tab, payments)
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
            return detail.render_tab(request, tab, payment_forms=forms_list)
        messages.success(request, f'Comanda #{tab.number} fechada. As receitas foram lançadas.')
        return redirect('sales:tab_detail', pk=tab.pk)


class TabCancelView(BusinessRequiredMixin, View):
    """Somente o dono cancela comandas (operator_allowed permanece False)."""

    def post(self, request, pk):
        tab = get_object_or_404(Tab, pk=pk, business=self.business)
        try:
            cancel_tab(self.business, request.user, tab)
            messages.success(
                request, f'Comanda #{tab.number} cancelada. Receitas canceladas e estoque estornado.'
            )
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
        return redirect('sales:tab_detail', pk=tab.pk)
