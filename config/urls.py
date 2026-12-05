from django.contrib import admin
from django.urls import include, path

from accounts.forms import AdminLoginForm
from prices.views import catalog

admin.site.login_form = AdminLoginForm

urlpatterns = [
    path('', catalog, name='home'),
    path('', include('prices.urls')),
    path('accounts/', include('accounts.urls')),
    path('admin/', admin.site.urls),
]
