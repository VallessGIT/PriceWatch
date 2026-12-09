import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db
PASSWORD = 'River!Stone9Lemon'


def test_admin_login_uses_project_form(client):
    response = client.get(reverse('admin:login'))
    assert response.status_code == 200
    assert 'Вход в админку' in response.content.decode()
    assert b'accounts/site.css' in response.content
    assert reverse('accounts:register').encode() not in response.content


@pytest.mark.parametrize(
    'staff,active,allowed',
    [
        (True, True, True),
        (False, True, False),
        (True, False, False),
    ],
)
def test_admin_login_checks_staff_and_active(client, staff, active, allowed):
    user = get_user_model().objects.create_user(
        username='reader',
        password=PASSWORD,
        is_staff=staff,
        is_active=active,
    )
    page = client.get(reverse('admin:login'))
    response = client.post(
        reverse('admin:login'),
        {
            'username': user.username,
            'password': PASSWORD,
            'next': page.context['next'],
        },
    )
    if allowed:
        assert response.status_code == 302
        assert response.url == reverse('admin:index')
        assert client.session['_auth_user_id'] == str(user.pk)
    else:
        assert response.status_code == 200
        assert response.context['form'].non_field_errors()
        assert '_auth_user_id' not in client.session
        assert PASSWORD.encode() not in response.content
        assert (
            response.context['form']['password'].field.widget.attrs['aria-describedby']
            == 'login-errors'
        )


def test_admin_login_rejects_wrong_password(client):
    get_user_model().objects.create_user(username='manager', password=PASSWORD, is_staff=True)
    response = client.post(
        reverse('admin:login'), {'username': 'manager', 'password': 'Wrong!8Password'}
    )
    assert response.status_code == 200
    assert 'Проверьте имя, пароль и права администратора' in response.content.decode()
    assert b'Wrong!8Password' not in response.content
    assert '_auth_user_id' not in client.session


def test_admin_login_preserves_local_destination(client):
    user = get_user_model().objects.create_superuser(username='manager', password=PASSWORD)
    destination = reverse('admin:auth_user_changelist')
    response = client.post(
        reverse('admin:login'),
        {
            'username': user.username,
            'password': PASSWORD,
            'next': destination,
        },
        follow=True,
    )
    assert response.redirect_chain == [(destination, 302)]
    assert response.status_code == 200


def test_admin_login_rejects_external_destination(client):
    get_user_model().objects.create_user(username='manager', password=PASSWORD, is_staff=True)
    response = client.post(
        reverse('admin:login'),
        {
            'username': 'manager',
            'password': PASSWORD,
            'next': 'https://evil.example/',
        },
    )
    assert response.status_code == 302
    assert response.url == reverse('home')


def test_admin_login_requires_csrf():
    get_user_model().objects.create_user(username='manager', password=PASSWORD, is_staff=True)
    client = Client(enforce_csrf_checks=True)
    credentials = {'username': 'manager', 'password': PASSWORD}
    assert client.post(reverse('admin:login'), credentials).status_code == 403
    assert '_auth_user_id' not in client.session
    page = client.get(reverse('admin:login'))
    response = client.post(
        reverse('admin:login'),
        {
            **credentials,
            'csrfmiddlewaretoken': page.cookies['csrftoken'].value,
            'next': page.context['next'],
        },
    )
    assert response.status_code == 302
    assert response.url == reverse('admin:index')


def test_authenticated_staff_skips_admin_login(client):
    user = get_user_model().objects.create_user(username='manager', is_staff=True)
    client.force_login(user)
    response = client.get(reverse('admin:login'))
    assert response.status_code == 302
    assert response.url == reverse('admin:index')


def test_authenticated_member_can_switch_account(client):
    user = get_user_model().objects.create_user(username='member')
    client.force_login(user)
    response = client.get(reverse('admin:login'))
    assert response.status_code == 200
    assert 'Сейчас вы вошли как member' in response.content.decode()
