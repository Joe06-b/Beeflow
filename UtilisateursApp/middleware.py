from django.shortcuts import redirect


class BloquerResetSiConnecteMiddleware:
    """Redirige les utilisateurs déjà connectés s'ils accèdent aux pages de réinitialisation."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and (
            request.path.startswith('/comptes/password_reset/')
            or request.path.startswith('/comptes/reset/')
        ):
            return redirect('dispatch_connexion')

        return self.get_response(request)
