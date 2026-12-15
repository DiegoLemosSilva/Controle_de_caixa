from django.urls import path

from . import views

app_name = 'revenues'

urlpatterns = [
    path('', views.RevenueDashboardView.as_view(), name='dashboard'),
    path('lancar/', views.RevenueCreateView.as_view(), name='revenue_create'),
    path('<int:pk>/cancelar/', views.RevenueCancelView.as_view(), name='revenue_cancel'),
    path('<int:pk>/excluir/', views.RevenueDeleteView.as_view(), name='revenue_delete'),
    path('a-receber/', views.ScheduledListView.as_view(), name='scheduled_list'),
    path('a-receber/nova/', views.ScheduledCreateView.as_view(), name='scheduled_create'),
    path('a-receber/<int:pk>/editar/', views.ScheduledUpdateView.as_view(), name='scheduled_update'),
    path('a-receber/<int:pk>/receber/', views.ScheduledReceiveView.as_view(), name='scheduled_receive'),
    path(
        'a-receber/<int:pk>/desfazer/',
        views.ScheduledUndoReceiveView.as_view(),
        name='scheduled_undo',
    ),
    path('a-receber/<int:pk>/cancelar/', views.ScheduledCancelView.as_view(), name='scheduled_cancel'),
    path('a-receber/<int:pk>/excluir/', views.ScheduledDeleteView.as_view(), name='scheduled_delete'),
    path(
        'a-receber/series/<int:pk>/',
        views.ScheduledSeriesDetailView.as_view(),
        name='scheduled_series_detail',
    ),
    path(
        'a-receber/series/<int:pk>/atualizar/',
        views.ScheduledSeriesUpdateView.as_view(),
        name='scheduled_series_update',
    ),
    path(
        'a-receber/series/<int:pk>/cancelar/',
        views.ScheduledSeriesCancelView.as_view(),
        name='scheduled_series_cancel',
    ),
    path('maquininhas/', views.CardMachineListView.as_view(), name='machine_list'),
    path('maquininhas/nova/', views.CardMachineCreateView.as_view(), name='machine_create'),
    path('maquininhas/<int:pk>/editar/', views.CardMachineUpdateView.as_view(), name='machine_update'),
    path(
        'maquininhas/<int:pk>/alternar/',
        views.CardMachineToggleActiveView.as_view(),
        name='machine_toggle_active',
    ),
]
