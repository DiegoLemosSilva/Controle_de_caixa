from django.urls import path

from . import views

app_name = 'receivables'

urlpatterns = [
    path('', views.FiadoListView.as_view(), name='fiado_list'),
    path('novo/', views.FiadoQuickCreateView.as_view(), name='fiado_create'),
    path('<int:pk>/', views.FiadoAccountView.as_view(), name='fiado_account'),
]
