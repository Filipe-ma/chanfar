from rest_framework.throttling import SimpleRateThrottle


class LoginThrottle(SimpleRateThrottle):
    """Limita tentativas por conta. (Os pedidos chegam via proxy do Next, por
    isso o IP sozinho não distingue os utilizadores.)"""

    scope = "login"

    def get_cache_key(self, request, view):
        username = str(request.data.get("username", "")).strip().lower()[:150]
        return self.cache_format % {"scope": self.scope, "ident": username or self.get_ident(request)}
