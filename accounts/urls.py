from django.contrib.auth.decorators import login_not_required
from django.urls import path

from .views import ProfileView, RegisterView, SignInView, SignOutView, UserListView

app_name = 'accounts'

urlpatterns = [
    path('register/', login_not_required(RegisterView.as_view()), name='register'),
    path('login/', SignInView.as_view(), name='login'),
    path('logout/', SignOutView.as_view(), name='logout'),
    path('profile/', ProfileView.as_view(), name='profile'),
    path('users/', UserListView.as_view(), name='users'),
]
