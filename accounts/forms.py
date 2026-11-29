from django.contrib.auth.forms import UserCreationForm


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
