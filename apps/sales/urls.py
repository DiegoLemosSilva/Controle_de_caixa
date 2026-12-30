from django.urls import path

from . import views

app_name = 'sales'

urlpatterns = [
    path('', views.TabListView.as_view(), name='tab_list'),
    path('abrir/', views.TabOpenView.as_view(), name='tab_open'),
    path('<int:pk>/', views.TabDetailView.as_view(), name='tab_detail'),
    path('<int:pk>/itens/<int:item_pk>/remover/', views.TabRemoveItemView.as_view(), name='tab_remove_item'),
    path('<int:pk>/fechar/', views.TabCloseView.as_view(), name='tab_close'),
    path('<int:pk>/cancelar/', views.TabCancelView.as_view(), name='tab_cancel'),
]
