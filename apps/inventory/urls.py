from django.urls import path

from . import views

app_name = 'inventory'

urlpatterns = [
    path('', views.ProductListView.as_view(), name='product_list'),
    path('novo/', views.ProductCreateView.as_view(), name='product_create'),
    path('<int:pk>/editar/', views.ProductUpdateView.as_view(), name='product_update'),
    path('<int:pk>/alternar/', views.ProductToggleActiveView.as_view(), name='product_toggle_active'),
    path('<int:pk>/estoque/', views.StockMovementView.as_view(), name='stock_movement'),
    path('movimentos/<int:pk>/desfazer/', views.StockMovementUndoView.as_view(), name='stock_movement_undo'),
    path('tanques/', views.BulkStockListView.as_view(), name='bulk_list'),
    path('tanques/<int:pk>/alternar/', views.BulkStockToggleActiveView.as_view(), name='bulk_toggle_active'),
    path('tanques/<int:pk>/movimentos/', views.BulkMovementView.as_view(), name='bulk_movement'),
    path('engarrafar/', views.BottleView.as_view(), name='bottle'),
    path('engarrafar/<int:pk>/desfazer/', views.BottlingUndoView.as_view(), name='bottling_undo'),
]
