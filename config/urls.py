from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from accounts.forms import AdminLoginForm

admin.site.login_form = AdminLoginForm

urlpatterns = [
    path('', TemplateView.as_view(template_name='accounts/home.html'), name='home'),
    path('', include('prices.urls')),
    path('accounts/', include('accounts.urls')),
    path('admin/', admin.site.urls),
]
