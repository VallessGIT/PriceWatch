from django.urls import path

from . import views

app_name = 'prices'
urlpatterns = [
    path('analytics/', views.analytics, name='analytics'),
    path('products/<int:pk>/', views.product_detail, name='product'),
    path('products/<int:pk>/chart.png', views.product_chart, name='chart'),
]
