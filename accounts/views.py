from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.auth.views import LoginView, LogoutView
from django.contrib.messages.views import SuccessMessageMixin
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.generic import CreateView, ListView, TemplateView

from .forms import LoginForm, RegistrationForm


class RegisterView(SuccessMessageMixin, CreateView):
    template_name = 'accounts/register.html'
    form_class = RegistrationForm
    success_url = reverse_lazy('accounts:login')
    success_message = 'Аккаунт создан, теперь можно войти'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect('home')
        return super().dispatch(request, *args, **kwargs)


class SignInView(SuccessMessageMixin, LoginView):
    template_name = 'accounts/login.html'
    form_class = LoginForm
    redirect_authenticated_user = True
    success_message = 'Вы вошли в аккаунт'


class SignOutView(LogoutView):
    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.success(request, 'Вы вышли из аккаунта')
        return response


class ProfileView(LoginRequiredMixin, TemplateView):
    template_name = 'accounts/profile.html'


class UserListView(UserPassesTestMixin, ListView):
    template_name = 'accounts/users.html'
    context_object_name = 'accounts'
    paginate_by = 20

    def test_func(self):
        return self.request.user.is_active and self.request.user.is_staff

    def get_queryset(self):
        return (
            get_user_model()
            .objects.only('username', 'is_staff', 'date_joined')
            .order_by('username')
        )
