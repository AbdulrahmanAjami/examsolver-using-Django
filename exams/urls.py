from django.urls import path
from . import views

urlpatterns = [
    path('', views.exam_start, name='exam_start'),
    path('take/', views.exam_take, name='exam_take'),
    path('submit/', views.exam_submit, name='exam_submit'),
]
