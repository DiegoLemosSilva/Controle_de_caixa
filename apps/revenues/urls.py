from django.urls import path

from . import views

app_name = 'revenues'

urlpatterns = [
    path('', views.RevenueDashboardView.as_view(), name='dashboard'),
    path('lancar/', views.RevenueCreateView.as_view(), name='revenue_create'),
    path('<int:pk>/cancelar/', views.RevenueCancelView.as_view(), name='revenue_cancel'),
    path('<int:pk>/excluir/', views.RevenueDeleteView.as_view(), name='revenue_delete'),
    path('maquininhas/', views.CardMachineListView.as_view(), name='machine_list'),
    path('maquininhas/nova/', views.CardMachineCreateView.as_view(), name='machine_create'),
    path('maquininhas/<int:pk>/editar/', views.CardMachineUpdateView.as_view(), name='machine_update'),
    path(
        'maquininhas/<int:pk>/alternar/',
        views.CardMachineToggleActiveView.as_view(),
        name='machine_toggle_active',
    ),
]
