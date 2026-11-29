import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

pytestmark = pytest.mark.django_db


@pytest.fixture
def member():
    return get_user_model().objects.create_user(username='member')


@pytest.mark.parametrize('route', ['accounts:profile', 'accounts:users'])
def test_guest_is_sent_to_login(client, route):
    url = reverse(route)
    response = client.get(url)
    assert response.status_code == 302
    assert response.url == f'{reverse("accounts:login")}?next={url}'


def test_member_cannot_list_users(client, member):
    get_user_model().objects.create_user(username='private_other_account')
    client.force_login(member)
    response = client.get(reverse('accounts:users'))
    assert response.status_code == 403
    assert 'Доступ закрыт' in response.content.decode()
    assert b'private_other_account' not in response.content


def test_profile_uses_session_account_only(client, member):
    other = get_user_model().objects.create_user(username='private_other_account')
    client.force_login(member)
    response = client.get(reverse('accounts:profile'), {'user_id': other.pk})
    assert response.status_code == 200
    assert response.context['user'] == member
    assert b'private_other_account' not in response.content


def test_staff_can_list_users(client, member):
    admin = get_user_model().objects.create_user(username='manager', is_staff=True)
    client.force_login(admin)
    response = client.get(reverse('accounts:users'))
    assert response.status_code == 200
    assert set(response.context['accounts']) == {member, admin}
