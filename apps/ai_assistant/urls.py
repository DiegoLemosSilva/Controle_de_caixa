from django.urls import path

from . import views

app_name = 'ai_assistant'

urlpatterns = [
    path('', views.AnalysisListView.as_view(), name='analysis_list'),
]
