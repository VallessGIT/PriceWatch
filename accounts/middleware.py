from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.utils.cache import add_never_cache_headers


class PrivateSiteMiddleware(LoginRequiredMiddleware):
    def process_response(self, request, response):
        # Не показывать страницы и графики из кеша после выхода.
        add_never_cache_headers(response)
        return response
