"""URLs raiz do projeto Controle de Caixa."""

from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from apps.core.views import service_worker

urlpatterns = [
    path('service-worker.js', service_worker, name='service_worker'),
    path('admin/', admin.site.urls),

    path(
        'login/',
        auth_views.LoginView.as_view(template_name='registration/login.html'),
        name='login',
    ),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),

    path('', include('apps.revenues.urls')),
    path('clientes/', include('apps.customers.urls')),
    path('fiados/', include('apps.receivables.urls')),
    path('contas-a-pagar/', include('apps.payables.urls')),
    path('produtos/', include('apps.inventory.urls')),
    path('comandas/', include('apps.sales.urls')),
    path('planejamento/', include('apps.planning.urls')),
    path('projecao/', include('apps.projection.urls')),
    path('relatorio/', include('apps.reports.urls')),
    path('cartoes/', include('apps.cards.urls')),
]
