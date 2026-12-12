import pytest


@pytest.fixture
def reader(client, django_user_model):
    client.force_login(django_user_model.objects.create_user(username='catalog_reader'))
    return client
