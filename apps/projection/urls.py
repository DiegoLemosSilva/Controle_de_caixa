from django.urls import path

from . import views

app_name = 'projection'

urlpatterns = [
    path('', views.ProjectionView.as_view(), name='projection'),
]
