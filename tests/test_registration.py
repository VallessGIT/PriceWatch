import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db
PASSWORD = 'River!Stone9Lemon'


@pytest.fixture
def registration_data():
    return {'username': 'reader', 'password1': PASSWORD, 'password2': PASSWORD}


def test_registration_page(client):
    response = client.get(reverse('accounts:register'))
    assert response.status_code == 200
    assert set(response.context['form'].fields) == {'username', 'password1', 'password2'}
    assert b'csrfmiddlewaretoken' in response.content


def test_registration_creates_regular_user_with_hashed_password(client, registration_data):
    response = client.post(
        reverse('accounts:register'),
        {
            **registration_data,
            'is_staff': 'on',
            'is_superuser': 'on',
        },
        follow=True,
    )
    assert response.redirect_chain == [(reverse('accounts:login'), 302)]
    user = get_user_model().objects.get(username='reader')
    assert user.check_password(PASSWORD)
    assert user.password != PASSWORD
    assert not user.is_staff and not user.is_superuser
    assert '_auth_user_id' not in client.session
    assert 'Аккаунт создан' in response.content.decode()


@pytest.mark.parametrize(
    'changes,field',
    [
        ({'username': ''}, 'username'),
        ({'username': 'bad name'}, 'username'),
        ({'username': 'x' * 151}, 'username'),
        ({'password2': 'Other!Secret7'}, 'password2'),
        ({'password1': '12345678', 'password2': '12345678'}, 'password2'),
        ({'password1': 'short', 'password2': 'short'}, 'password2'),
        ({'password1': 'password', 'password2': 'password'}, 'password2'),
        ({'password1': 'reader1234', 'password2': 'reader1234'}, 'password2'),
        ({'password1': '', 'password2': ''}, 'password1'),
    ],
)
def test_invalid_registration_does_not_create_user(client, registration_data, changes, field):
    response = client.post(reverse('accounts:register'), {**registration_data, **changes})
    assert response.status_code == 200
    assert field in response.context['form'].errors
    assert not get_user_model().objects.exists()


@pytest.mark.parametrize('username', ['reader', 'READER'])
def test_duplicate_username_is_rejected(client, registration_data, username):
    get_user_model().objects.create_user(username='reader', password=PASSWORD)
    response = client.post(
        reverse('accounts:register'), {**registration_data, 'username': username}
    )
    assert response.status_code == 200
    assert 'username' in response.context['form'].errors
    assert get_user_model().objects.count() == 1


def test_registration_requires_csrf_token(registration_data):
    client = Client(enforce_csrf_checks=True)
    response = client.post(reverse('accounts:register'), registration_data)
    assert response.status_code == 403
    assert not get_user_model().objects.exists()
    page = client.get(reverse('accounts:register'))
    response = client.post(
        reverse('accounts:register'),
        {
            **registration_data,
            'csrfmiddlewaretoken': page.cookies['csrftoken'].value,
        },
    )
    assert response.status_code == 302
    assert get_user_model().objects.count() == 1


def test_authenticated_user_cannot_register_another_account(client, registration_data):
    user = get_user_model().objects.create_user(username='existing', password=PASSWORD)
    client.force_login(user)
    response = client.post(reverse('accounts:register'), registration_data)
    assert response.status_code == 302
    assert response.url == reverse('home')
    assert get_user_model().objects.count() == 1
