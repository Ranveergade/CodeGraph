from django.urls import path
from . import views

app_name = 'analyzer'

urlpatterns = [
    path('index/', views.index, name='index'),
    path('analysis/', views.analysis, name='analysis'),
    path('analyze/', views.analyze, name='analyze'),
    path('import/github/', views.github_import, name='github_import'),
    path('graph/<int:pk>/', views.graph_detail, name='graph_detail'),
    path('history/', views.history, name='history'),
    path('graph/<int:pk>/delete/', views.delete_scan, name='delete_scan'),
]
