from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, ListView, UpdateView

from apps.businesses.mixins import BusinessRequiredMixin

from .forms import (
    BottleForm,
    BulkMovementForm,
    ProductForm,
)
from .models import Bottling, BulkMovement, BulkStock, Product, StockMovement
from .services import (
    bottle,
    DEFAULT_BULK_NAME,
    bulk_balances,
    register_bulk_adjustment,
    register_bulk_entry,
    register_bulk_loss,
    register_bulk_purchase,
    stock_balances,
    undo_bottling,
    undo_stock_movement,
)


def _error_message(exc):
    if hasattr(exc, 'messages') and exc.messages:
        return ' '.join(exc.messages)
    return str(exc)


class ProductFormMixin:
    template_name = 'inventory/product_form.html'
    form_class = ProductForm
    success_url = reverse_lazy('inventory:product_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['business'] = self.business
        return kwargs


class ProductListView(BusinessRequiredMixin, ListView):
    """Lista de produtos com saldo de estoque."""

    template_name = 'inventory/product_list.html'
    context_object_name = 'products'
    paginate_by = 50

    def get_queryset(self):
        queryset = Product.objects.filter(business=self.business).select_related(
            'bulk_stock'
        ).order_by('name', 'pk')
        query = self.request.GET.get('q', '').strip()
        if query:
            queryset = queryset.filter(Q(name__icontains=query) | Q(code__icontains=query))
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        balances = stock_balances(self.business)
        for product in context['products']:
            product.current_stock = balances.get(product.pk, 0)
        # Totais do painel (todos os produtos ativos da empresa, não só a página).
        active = Product.objects.filter(business=self.business, is_active=True)
        total_units = Decimal('0')
        total_liters = Decimal('0')
        for product in active:
            units = balances.get(product.pk, Decimal('0'))
            if units > 0:
                total_units += units
                if product.bulk_volume:
                    total_liters += units * product.bulk_volume
        context['query'] = self.request.GET.get('q', '').strip()
        context['active_count'] = active.count()
        context['total_units'] = total_units
        context['total_liters'] = total_liters
        return context


class ProductCreateView(ProductFormMixin, BusinessRequiredMixin, CreateView):
    def form_valid(self, form):
        form.instance.business = self.business
        messages.success(
            self.request,
            'Produto cadastrado. Registre uma entrada para informar o estoque inicial.',
        )
        return super().form_valid(form)


class ProductUpdateView(ProductFormMixin, BusinessRequiredMixin, UpdateView):
    def get_queryset(self):
        return Product.objects.filter(business=self.business)

    def form_valid(self, form):
        messages.success(
            self.request,
            'Produto atualizado. Vendas já lançadas mantêm o preço da época.',
        )
        return super().form_valid(form)


class ProductToggleActiveView(BusinessRequiredMixin, View):
    def post(self, request, pk):
        product = get_object_or_404(Product, pk=pk, business=self.business)
        product.is_active = not product.is_active
        product.save(update_fields=['is_active', 'updated_at'])
        state = 'ativado' if product.is_active else 'inativado'
        messages.success(request, f'Produto "{product.name}" {state}.')
        return redirect('inventory:product_list')


class StockMovementView(BusinessRequiredMixin, View):
    """Histórico de movimentações do produto, com opção de desfazer (dono)."""

    template_name = 'inventory/stock_movement.html'

    def get(self, request, pk):
        product = get_object_or_404(Product, pk=pk, business=self.business)
        movements = StockMovement.objects.filter(
            business=self.business, product=product
        ).select_related('created_by', 'reversed_by', 'bottling')[:100]
        return render(request, self.template_name, {
            'product': product,
            'movements': movements,
            'current_stock': product.stock,
        })


class StockMovementUndoView(BusinessRequiredMixin, View):
    """Desfaz uma entrada, perda ou ajuste por estorno. Somente o dono."""

    def post(self, request, pk):
        movement = get_object_or_404(StockMovement, pk=pk, business=self.business)
        try:
            undo_stock_movement(self.business, request.user, movement)
            messages.success(request, 'Operação desfeita: o estorno foi registrado no histórico.')
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
        return redirect('inventory:stock_movement', pk=movement.product_id)


# --- Tanque (estoque a granel) ---------------------------------------------

class BulkStockListView(BusinessRequiredMixin, View):
    """Saldo e movimentos da Pinga, sem cadastro prévio."""

    template_name = 'inventory/bulk_list.html'

    def _pinga(self):
        return BulkStock.objects.filter(
            business=self.business, name__iexact=DEFAULT_BULK_NAME,
        ).first()

    def _render(self, request, form):
        bulk = self._pinga()
        movements = BulkMovement.objects.none()
        if bulk:
            movements = BulkMovement.objects.filter(
                business=self.business, bulk_stock=bulk,
            ).select_related('created_by', 'bottling')[:100]
        balances = stock_balances(self.business)
        bottled_items = []
        bottled_liters = Decimal('0')
        bottled_units = Decimal('0')
        products = Product.objects.filter(
            business=self.business, is_active=True, bulk_stock__isnull=False,
            bulk_volume__isnull=False,
        ).order_by('name')
        for product in products:
            units = balances.get(product.pk, Decimal('0'))
            if units <= 0:
                continue
            liters = units * product.bulk_volume
            bottled_items.append({'product': product, 'units': units, 'liters': liters})
            bottled_units += units
            bottled_liters += liters
        current_balance = bulk.balance if bulk else Decimal('0')
        total_liters = current_balance + bottled_liters
        bulk_pct = bottled_pct = 0
        if total_liters > 0:
            bottled_pct = int((bottled_liters / total_liters * 100).quantize(Decimal('1')))
            bulk_pct = 100 - bottled_pct
        max_item_liters = max((item['liters'] for item in bottled_items), default=Decimal('0'))
        for item in bottled_items:
            item['share'] = (
                int((item['liters'] / max_item_liters * 100).quantize(Decimal('1')))
                if max_item_liters > 0 else 0
            )
        return render(request, self.template_name, {
            'bulk': bulk,
            'current_balance': current_balance,
            'movements': movements,
            'form': form,
            'bottled_items': bottled_items,
            'bottled_liters': bottled_liters,
            'bottled_units': bottled_units,
            'total_liters': total_liters,
            'bulk_pct': bulk_pct,
            'bottled_pct': bottled_pct,
        })

    def get(self, request):
        return self._render(request, BulkMovementForm())

    def post(self, request):
        form = BulkMovementForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                if data['kind'] == 'entry':
                    register_bulk_purchase(
                        self.business, request.user, DEFAULT_BULK_NAME, data['liters'],
                        data['reason'], purchase_amount=data['purchase_amount'],
                        freight_amount=data['freight_amount'],
                    )
                else:
                    bulk = self._pinga()
                    if bulk is None:
                        raise ValidationError('Registre uma entrada antes de movimentar a Pinga.')
                    if data['kind'] == 'loss':
                        register_bulk_loss(
                            self.business, request.user, bulk, data['liters'], data['reason'],
                        )
                    else:
                        register_bulk_adjustment(
                            self.business, request.user, bulk, data['liters'], data['reason'],
                        )
            except ValidationError as exc:
                form.add_error(None, _error_message(exc))
            else:
                messages.success(request, 'Movimentação da Pinga registrada.')
                return redirect('inventory:bulk_list')
        return self._render(request, form)


class BulkStockToggleActiveView(BusinessRequiredMixin, View):
    def post(self, request, pk):
        bulk = get_object_or_404(BulkStock, pk=pk, business=self.business)
        bulk.is_active = not bulk.is_active
        bulk.save(update_fields=['is_active', 'updated_at'])
        state = 'ativado' if bulk.is_active else 'inativado'
        messages.success(request, f'Tanque "{bulk.name}" {state}.')
        return redirect('inventory:bulk_list')


class BulkMovementView(BusinessRequiredMixin, View):
    """Histórico do tanque e registro de entrada, perda ou ajuste em litros."""

    template_name = 'inventory/bulk_movement.html'

    def _get_bulk(self, pk):
        return get_object_or_404(BulkStock, pk=pk, business=self.business)

    def _render(self, request, bulk, form):
        movements = BulkMovement.objects.filter(
            business=self.business, bulk_stock=bulk
        ).select_related('created_by')[:100]
        return render(request, self.template_name, {
            'bulk': bulk,
            'form': form,
            'movements': movements,
            'current_balance': bulk.balance,
        })

    def get(self, request, pk):
        return self._render(request, self._get_bulk(pk), BulkMovementForm())

    def post(self, request, pk):
        bulk = self._get_bulk(pk)
        form = BulkMovementForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                if data['kind'] == 'entry':
                    if bulk.name.casefold() != DEFAULT_BULK_NAME.casefold():
                        raise ValidationError(
                            'Novas entradas devem ser registradas no estoque bruto da Pinga.'
                        )
                    register_bulk_entry(
                        self.business, request.user, bulk, data['liters'], data['reason'],
                        purchase_amount=data['purchase_amount'],
                        freight_amount=data['freight_amount'],
                    )
                elif data['kind'] == 'loss':
                    register_bulk_loss(
                        self.business, request.user, bulk, data['liters'], data['reason'],
                    )
                else:
                    register_bulk_adjustment(
                        self.business, request.user, bulk, data['liters'], data['reason'],
                    )
            except ValidationError as exc:
                form.add_error(None, _error_message(exc))
            else:
                messages.success(request, 'Movimento do tanque registrado.')
                return redirect('inventory:bulk_movement', pk=bulk.pk)
        return self._render(request, bulk, form)


class BottleView(BusinessRequiredMixin, View):
    """Engarrafar: dono e Operador. Abate litros do tanque e soma ao estoque de venda."""

    operator_allowed = True
    template_name = 'inventory/bottle.html'

    def _render(self, request, form):
        from apps.businesses.services import user_is_operator

        balances = bulk_balances(self.business)
        bulks = list(BulkStock.objects.filter(business=self.business, is_active=True))
        for bulk in bulks:
            bulk.current_balance = balances.get(bulk.pk, 0)
        sale_stock = stock_balances(self.business)
        products = list(form.fields['product'].queryset)
        for product in products:
            product.tank_balance = balances.get(product.bulk_stock_id, Decimal('0'))
            product.sale_stock = sale_stock.get(product.pk, Decimal('0'))
        selected_product = str(form['product'].value() or '')
        recent = Bottling.objects.filter(business=self.business).select_related(
            'product', 'bulk_stock', 'created_by'
        )[:30]
        return render(request, self.template_name, {
            'form': form,
            'bulks': bulks,
            'products': products,
            'selected_product': selected_product,
            'recent': recent,
            'can_undo': not user_is_operator(request.user),
        })

    def get(self, request):
        return self._render(request, BottleForm(business=self.business))

    def post(self, request):
        form = BottleForm(request.POST, business=self.business)
        if form.is_valid():
            try:
                bottling = bottle(
                    self.business, request.user,
                    form.cleaned_data['product'], form.cleaned_data['units'],
                )
            except ValidationError as exc:
                form.add_error(None, _error_message(exc))
            else:
                messages.success(
                    request,
                    f'{bottling.units} x {bottling.product.name} engarrafado(s): '
                    f'{bottling.liters} L abatidos do tanque "{bottling.bulk_stock.name}".',
                )
                return redirect('inventory:bottle')
        return self._render(request, form)


class BottlingUndoView(BusinessRequiredMixin, View):
    """Desfazer engarrafamento: somente o dono (operator_allowed permanece False)."""

    def post(self, request, pk):
        bottling = get_object_or_404(Bottling, pk=pk, business=self.business)
        try:
            undo_bottling(self.business, request.user, bottling)
            messages.success(
                request, 'Engarrafamento desfeito: litros devolvidos ao tanque.'
            )
        except ValidationError as exc:
            messages.error(request, _error_message(exc))
        next_url = request.POST.get('next', '')
        if next_url and url_has_allowed_host_and_scheme(
                next_url, allowed_hosts={request.get_host()},
                require_https=request.is_secure()):
            return redirect(next_url)
        return redirect('inventory:bottle')
