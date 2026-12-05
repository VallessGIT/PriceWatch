from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.exceptions import ValidationError


class RegistrationForm(UserCreationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.label_suffix = ''
        self.fields['username'].help_text = ''
        self.fields['password2'].label = 'Повтор пароля'
        self.fields['password2'].help_text = ''


class LoginForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        'invalid_login': 'Неверное имя пользователя или пароль',
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.label_suffix = ''

    def clean(self):
        try:
            return super().clean()
        except ValidationError:
            self.fields['password'].widget.attrs.update(
                {
                    'aria-invalid': 'true',
                    'aria-describedby': 'login-errors',
                }
            )
            raise


class AdminLoginForm(AdminAuthenticationForm, LoginForm):
    error_messages = {
        **AdminAuthenticationForm.error_messages,
        'invalid_login': 'Проверьте имя, пароль и права администратора',
    }
