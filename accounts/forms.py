from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.exceptions import ValidationError


class RegistrationForm(UserCreationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.label_suffix = ''
        self.fields['username'].help_text = 'До 150 символов: буквы, цифры и @ . + - _'
        self.fields['password2'].label = 'Повтор пароля'
        self.fields['password2'].help_text = ''
        for name, placeholder in {
            'username': 'Введите имя пользователя',
            'password1': 'Введите пароль',
            'password2': 'Введите пароль еще раз',
        }.items():
            self.fields[name].widget.attrs['placeholder'] = placeholder


class LoginForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        'invalid_login': 'Неверное имя пользователя или пароль',
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.label_suffix = ''
        self.fields['username'].widget.attrs['placeholder'] = 'Введите имя пользователя'
        self.fields['password'].widget.attrs['placeholder'] = 'Введите пароль'

    def clean(self):
        try:
            return super().clean()
        except ValidationError:
            self.fields['password'].widget.attrs.update({
                'aria-invalid': 'true', 'aria-describedby': 'login-errors',
            })
            raise


class AdminLoginForm(AdminAuthenticationForm, LoginForm):
    error_messages = {
        **AdminAuthenticationForm.error_messages,
        'invalid_login': 'Проверьте имя, пароль и права администратора',
    }
