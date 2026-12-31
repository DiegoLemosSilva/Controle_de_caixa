from django.urls import path

from . import views

app_name = 'cards'

urlpatterns = [
    path('', views.CardListView.as_view(), name='card_list'),
    path('novo/', views.CardCreateView.as_view(), name='card_create'),
    path('<int:pk>/', views.CardDetailView.as_view(), name='card_detail'),
    path('<int:pk>/compras/', views.PurchaseCreateView.as_view(), name='purchase_create'),
    path('compras/<int:pk>/remover/', views.PurchaseRemoveView.as_view(), name='purchase_remove'),
]
