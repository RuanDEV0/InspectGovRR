from django.urls import path

from . import comparison, views

app_name = 'pagamentos'

urlpatterns = [
    path('', views.index, name='index'),
    path('comparar/', comparison.compare, name='compare'),
]
