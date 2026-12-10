"""Context processor que expõe a empresa ativa para os templates."""

from .services import get_business_for_user, user_is_operator


def active_business(request):
    """
    Adiciona ao contexto de todos os templates:
    - `active_business`: a empresa vinculada ao usuário autenticado.
    - `is_operator`: True se o usuário pertencer ao grupo "Operador",
      usado para ocultar links de navegação que ele não pode acessar.
    """
    user = getattr(request, 'user', None)
    business = get_business_for_user(user) if user else None

    return {
        'active_business': business,
        'is_operator': user_is_operator(user) if user else False,
    }
