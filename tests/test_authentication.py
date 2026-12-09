import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db
PASSWORD = 'River!Stone9Lemon'


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username='reader', password=PASSWORD)


def test_login_page(client):
    response = client.get(reverse('accounts:login'))
    assert response.status_code == 200
    assert b'csrfmiddlewaretoken' in response.content
    assert set(response.context['form'].fields) == {'username', 'password'}


def test_login_starts_session_and_shows_success(client, user):
    response = client.post(
        reverse('accounts:login'),
        {
            'username': user.username,
            'password': PASSWORD,
        },
        follow=True,
    )
    assert response.redirect_chain == [(reverse('home'), 302)]
    assert client.session['_auth_user_id'] == str(user.pk)
    assert response.context['user'].is_authenticated
    assert 'Вы вошли в аккаунт' in response.content.decode()


@pytest.mark.parametrize(
    'username,password',
    [
        ('reader', 'Wrong!Pass0'),
        ('unknown', PASSWORD),
    ],
)
def test_invalid_credentials_do_not_start_session(client, user, username, password):
    response = client.post(reverse('accounts:login'), {'username': username, 'password': password})
    assert response.status_code == 200
    assert response.context['form'].non_field_errors()
    assert 'Неверное имя пользователя или пароль' in response.content.decode()
    assert response.context['form']['password'].field.widget.attrs['aria-invalid'] == 'true'
    assert (
        response.context['form']['password'].field.widget.attrs['aria-describedby']
        == 'login-errors'
    )
    html = response.content.decode()
    assert (
        html.index('name="password"')
        < html.index('id="login-errors"')
        < html.index('type="submit"')
    )
    assert password.encode() not in response.content
    assert '_auth_user_id' not in client.session


def test_inactive_user_cannot_log_in(client, user):
    user.is_active = False
    user.save(update_fields=['is_active'])
    response = client.post(
        reverse('accounts:login'), {'username': user.username, 'password': PASSWORD}
    )
    assert response.status_code == 200
    assert response.context['form'].non_field_errors()
    assert '_auth_user_id' not in client.session


def test_login_requires_both_fields(client):
    response = client.post(reverse('accounts:login'), {})
    assert response.status_code == 200
    assert set(response.context['form'].errors) == {'username', 'password'}
    assert '_auth_user_id' not in client.session


def test_login_preserves_safe_local_destination(client, user):
    response = client.post(
        reverse('accounts:login'),
        {
            'username': user.username,
            'password': PASSWORD,
            'next': '/?from=login',
        },
    )
    assert response.status_code == 302
    assert response.url == '/?from=login'


@pytest.mark.parametrize(
    'destination',
    [
        'https://evil.example/',
        '//evil.example/',
        'http://testserver.evil.example/',
        'javascript:alert(1)',
    ],
)
def test_login_rejects_external_destinations(client, user, destination):
    response = client.post(
        reverse('accounts:login'),
        {
            'username': user.username,
            'password': PASSWORD,
            'next': destination,
        },
    )
    assert response.status_code == 302
    assert response.url == reverse('home')


@pytest.mark.parametrize('method', ['get', 'post'])
def test_authenticated_user_is_redirected_from_login(client, user, method):
    client.force_login(user)
    response = getattr(client, method)(reverse('accounts:login'))
    assert response.status_code == 302
    assert response.url == reverse('home')
    assert client.session['_auth_user_id'] == str(user.pk)


def test_logout_ends_session_and_shows_success(client, user):
    client.force_login(user)
    response = client.post(reverse('accounts:logout'), follow=True)
    assert response.redirect_chain == [(reverse('accounts:login'), 302)]
    assert '_auth_user_id' not in client.session
    assert not response.context['user'].is_authenticated
    assert 'Вы вышли из аккаунта' in response.content.decode()


def test_get_request_does_not_log_out(client, user):
    client.force_login(user)
    response = client.get(reverse('accounts:logout'))
    assert response.status_code == 405
    assert client.session['_auth_user_id'] == str(user.pk)


def test_login_and_logout_require_csrf_token(user):
    client = Client(enforce_csrf_checks=True)
    credentials = {'username': user.username, 'password': PASSWORD}
    assert client.post(reverse('accounts:login'), credentials).status_code == 403
    assert '_auth_user_id' not in client.session
    page = client.get(reverse('accounts:login'))
    response = client.post(
        reverse('accounts:login'),
        {
            **credentials,
            'csrfmiddlewaretoken': page.cookies['csrftoken'].value,
        },
        follow=True,
    )
    assert response.status_code == 200
    assert client.session['_auth_user_id'] == str(user.pk)
    assert client.post(reverse('accounts:logout')).status_code == 403
    assert client.session['_auth_user_id'] == str(user.pk)
    response = client.post(
        reverse('accounts:logout'),
        {
            'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
        },
    )
    assert response.status_code == 302
    assert '_auth_user_id' not in client.session
