from django.urls import re_path

from . import views

app_name = 'api'

urlpatterns = [
    # A barra final é opcional para o consumidor não errar a grafia.
    re_path(r'^status/?$', views.status, name='status'),
    re_path(r'^pagamentos/resumo/?$', views.payments_summary, name='payments-summary'),
    re_path(r'^pagamentos/comparacao/?$', views.payments_comparison, name='payments-comparison'),
]
