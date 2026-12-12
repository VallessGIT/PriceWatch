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


def test_staff_loses_access_after_role_is_revoked(client):
    admin = get_user_model().objects.create_user(username='manager', is_staff=True)
    client.force_login(admin)
    assert client.get(reverse('accounts:users')).status_code == 200
    admin.is_staff = False
    admin.save(update_fields=['is_staff'])
    assert client.get(reverse('accounts:users')).status_code == 403


@pytest.mark.parametrize('route', ['accounts:profile', 'accounts:users'])
def test_deactivated_account_loses_session_access(client, route):
    admin = get_user_model().objects.create_user(username='manager', is_staff=True)
    client.force_login(admin)
    admin.is_active = False
    admin.save(update_fields=['is_active'])
    response = client.get(reverse(route))
    assert response.status_code == 302
    assert response.url.startswith(reverse('accounts:login'))


@pytest.mark.parametrize('route', ['accounts:profile', 'accounts:users'])
def test_read_only_pages_reject_role_changes(client, route):
    admin = get_user_model().objects.create_user(username='manager', is_staff=True)
    member = get_user_model().objects.create_user(username='member')
    client.force_login(admin)
    response = client.post(
        reverse(route), {'user_id': member.pk, 'is_staff': True, 'is_superuser': True}
    )
    assert response.status_code == 405
    member.refresh_from_db()
    assert not member.is_staff
    assert not member.is_superuser


def test_member_cannot_grant_access_with_request_parameters(client, member):
    client.force_login(member)
    assert client.get(reverse('accounts:users'), {'is_staff': 'true'}).status_code == 403
    assert client.post(reverse('accounts:users'), {'is_staff': 'true'}).status_code == 403
    member.refresh_from_db()
    assert not member.is_staff


def test_user_list_paginates_without_exposing_credentials(client):
    model = get_user_model()
    admin = model.objects.create_user(username='a_manager', is_staff=True)
    member = model.objects.create_user(
        username='b_member', password='Private!8Password', email='private@example.test'
    )
    model.objects.bulk_create([model(username=f'user_{number:02}') for number in range(21)])
    client.force_login(admin)
    first = client.get(reverse('accounts:users'))
    second = client.get(reverse('accounts:users'), {'page': 2})
    assert first.status_code == second.status_code == 200
    assert len(first.context['accounts']) == 20
    assert len(second.context['accounts']) == 3
    assert not set(first.context['accounts']) & set(second.context['accounts'])
    assert first.context['paginator'].count == 23
    assert member.password.encode() not in first.content
    assert member.email.encode() not in first.content
    assert client.get(reverse('accounts:users'), {'page': 99}).status_code == 404


def test_django_admin_enforces_model_permissions(client, member):
    staff = get_user_model().objects.create_user(username='staff', is_staff=True)
    client.force_login(staff)
    assert client.get(reverse('admin:index')).status_code == 200
    assert client.get(reverse('admin:auth_user_changelist')).status_code == 403
    assert (
        client.post(
            reverse('admin:auth_user_change', args=[member.pk]), {'is_superuser': True}
        ).status_code
        == 403
    )
    member.refresh_from_db()
    assert not member.is_superuser
    superuser = get_user_model().objects.create_superuser(
        username='root', password='Admin!9Password'
    )
    client.force_login(superuser)
    assert client.get(reverse('admin:auth_user_changelist')).status_code == 200


def test_member_cannot_enter_django_admin(client, member):
    client.force_login(member)
    response = client.get(reverse('admin:index'))
    assert response.status_code == 302
    assert response.url.startswith(reverse('admin:login'))


@pytest.mark.parametrize(
    'url',
    [
        '/',
        '/products/1/',
        '/products/1/chart.png',
        '/admin/',
        '/admin/prices/collectionpoint/sync/',
    ],
)
def test_private_urls_require_login(client, url):
    response = client.get(url)
    assert response.status_code == 302
    login = 'admin:login' if url == '/admin/' else 'accounts:login'
    assert response.url == f'{reverse(login)}?next={url}'


def test_catalog_is_private_after_logout(client, member):
    client.force_login(member)
    response = client.get('/')
    assert response.status_code == 200 and 'no-store' in response['Cache-Control']
    client.post(reverse('accounts:logout'))
    assert client.get('/').status_code == 302
