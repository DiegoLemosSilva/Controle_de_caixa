from django.contrib import messages
from django.urls import reverse_lazy
from django.views.generic import CreateView, ListView, UpdateView

from apps.businesses.mixins import BusinessRequiredMixin

from .forms import CustomerForm
from .models import Customer


class CustomerListView(BusinessRequiredMixin, ListView):
    """Cadastro de clientes. Lançamentos e saldos ficam em Fiados."""

    template_name = 'customers/customer_list.html'
    context_object_name = 'customers'
    paginate_by = 50

    def get_queryset(self):
        queryset = Customer.objects.filter(business=self.business).order_by('name', 'pk')
        query = self.request.GET.get('q', '').strip()
        return queryset.filter(name__icontains=query) if query else queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['query'] = self.request.GET.get('q', '').strip()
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
