from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from apps.businesses.mixins import BusinessRequiredMixin

from .forms import CardForm, PurchaseForm
from .models import CardPurchase, CreditCard
from .services import (
    add_purchase,
    create_card,
    default_period,
    due_date_for,
    get_invoice,
    invoice_total,
    normalize_period,
    remove_purchase,
)

MONTH_NAMES_PT = [
    '', 'Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
    'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro',
]


def _first_error(exc):
    return '; '.join(exc.messages)


def _period_from_request(request, card):
    """(ano, mês) pedidos na URL; sem parâmetros usa a próxima fatura a vencer."""
    try:
        year = int(request.GET.get('year'))
        month = int(request.GET.get('month'))
    except (TypeError, ValueError):
        return default_period(card)
    try:
        return normalize_period(year, month)
    except ValidationError:
        return default_period(card)


class CardListView(BusinessRequiredMixin, TemplateView):
    template_name = 'cards/card_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        rows = []
        grand_total = 0
        for card in CreditCard.objects.filter(business=self.business):
            year, month = default_period(card)
            invoice = get_invoice(self.business, card, year, month)
            total = invoice_total(invoice) if invoice else 0
            if card.is_active:
                grand_total += total
            rows.append({
                'card': card,
                'year': year,
                'month': month,
                'due_date': due_date_for(card, year, month),
                'total': total,
                'status': invoice.payable.status if invoice and invoice.payable else None,
            })
        context['rows'] = rows
        context['grand_total'] = grand_total
        return context


class CardCreateView(BusinessRequiredMixin, View):
    template_name = 'cards/card_form.html'

    def get(self, request):
        return render(request, self.template_name, {'form': CardForm()})

    def post(self, request):
        form = CardForm(request.POST)
        if form.is_valid():
            try:
                card = create_card(
                    self.business, form.cleaned_data['name'], form.cleaned_data['due_day']
                )
            except ValidationError as exc:
                form.add_error(None, _first_error(exc))
            else:
                messages.success(request, f'Cartão "{card.name}" cadastrado.')
                return redirect('cards:card_detail', pk=card.pk)
        return render(request, self.template_name, {'form': form})


class CardDetailView(BusinessRequiredMixin, View):
    template_name = 'cards/card_detail.html'

    def get(self, request, pk, form=None):
        card = get_object_or_404(CreditCard, pk=pk, business=self.business)
        year, month = _period_from_request(request, card)
        invoice = get_invoice(self.business, card, year, month)
        today = timezone.localdate()
        purchases = list(invoice.purchases.all()) if invoice else []
        payable = invoice.payable if invoice else None
        previous_year, previous_month = normalize_period(year, month - 1) if year > 1900 else (year, month)
        next_year, next_month = normalize_period(year, month + 1) if year < 9998 else (year, month)
        context = {
            'card': card,
            'year': year,
            'month': month,
            'month_label': MONTH_NAMES_PT[month],
            'due_date': due_date_for(card, year, month),
            'invoice': invoice,
            'payable': payable,
            'purchases': purchases,
            'total': invoice_total(invoice) if invoice else 0,
            'is_paid': bool(payable and payable.status == payable.STATUS_PAID),
            'previous_year': previous_year,
            'previous_month': previous_month,
            'next_year': next_year,
            'next_month': next_month,
            'form': form or PurchaseForm(initial={'date': today}),
        }
        return render(request, self.template_name, context)


class PurchaseCreateView(BusinessRequiredMixin, View):
    def post(self, request, pk):
        card = get_object_or_404(CreditCard, pk=pk, business=self.business)
        try:
            year = int(request.POST.get('year'))
            month = int(request.POST.get('month'))
        except (TypeError, ValueError):
            messages.error(request, 'Período inválido.')
            return redirect('cards:card_detail', pk=card.pk)
        form = PurchaseForm(request.POST)
        url = f"{reverse('cards:card_detail', args=[card.pk])}?year={year}&month={month}"
        if not form.is_valid():
            messages.error(request, 'Confira os dados da compra: data, descrição e valor.')
            return redirect(url)
        data = form.cleaned_data
        try:
            add_purchase(
                self.business, request.user, card, year, month,
                data['date'], data['description'], data['amount'],
            )
        except ValidationError as exc:
            messages.error(request, _first_error(exc))
        else:
            messages.success(request, 'Compra lançada na fatura.')
        return redirect(url)


class PurchaseRemoveView(BusinessRequiredMixin, View):
    def post(self, request, pk):
        purchase = get_object_or_404(
            CardPurchase.objects.select_related('invoice__card'), pk=pk, business=self.business,
        )
        card = purchase.invoice.card
        due = purchase.invoice.due_date
        url = f"{reverse('cards:card_detail', args=[card.pk])}?year={due.year}&month={due.month}"
        try:
            remove_purchase(self.business, request.user, purchase)
        except ValidationError as exc:
            messages.error(request, _first_error(exc))
        else:
            messages.success(request, 'Compra removida da fatura.')
        return redirect(url)
