import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_registration_login_profile_logout_with_csrf():
    client = Client(enforce_csrf_checks=True)
    password = 'River!Stone9Lemon'
    register = client.get(reverse('accounts:register'))
    response = client.post(
        reverse('accounts:register'),
        {
            'csrfmiddlewaretoken': register.cookies['csrftoken'].value,
            'username': 'new_reader',
            'password1': password,
            'password2': password,
        },
        follow=True,
    )
    assert response.request['PATH_INFO'] == reverse('accounts:login')
    assert 'Аккаунт создан' in response.content.decode()
    assert '_auth_user_id' not in client.session

    destination = reverse('accounts:profile')
    response = client.post(
        reverse('accounts:login'),
        {
            'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
            'username': 'new_reader',
            'password': 'Incorrect!8Password',
            'next': destination,
        },
    )
    assert response.status_code == 200
    assert response.context['form'].non_field_errors()
    assert response.context['next'] == destination
    assert b'Incorrect!8Password' not in response.content

    response = client.post(
        reverse('accounts:login'),
        {
            'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
            'username': 'new_reader',
            'password': password,
            'next': destination,
        },
        follow=True,
    )
    assert response.request['PATH_INFO'] == destination
    assert 'Личный кабинет' in response.content.decode()
    assert response.context['user'].get_username() == 'new_reader'

    response = client.post(
        reverse('accounts:logout'),
        {
            'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
        },
        follow=True,
    )
    assert 'Вы вышли из аккаунта' in response.content.decode()
    assert not response.context['user'].is_authenticated
    assert client.get(destination).status_code == 302


@pytest.mark.parametrize('role', ['guest', 'member', 'staff'])
def test_navigation_matches_access_role(client, role):
    if role != 'guest':
        user = get_user_model().objects.create_user(username='reader', is_staff=role == 'staff')
        client.force_login(user)
    html = client.get(reverse('home'), follow=True).content.decode()
    assert (f'href="{reverse("accounts:register")}"' in html) == (role == 'guest')
    assert (f'href="{reverse("accounts:login")}"' in html) == (role == 'guest')
    assert (f'href="{reverse("accounts:profile")}"' in html) == (role != 'guest')
    assert (f'href="{reverse("accounts:users")}"' in html) == (role == 'staff')
    assert (f'href="{reverse("admin:index")}"' in html) == (role == 'staff')
