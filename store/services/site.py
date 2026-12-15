from .accounts import get_favorites_context
from .cart import get_cart_context

def apply_common_context(request, context):
    context.update(get_cart_context(request))
    context.update(get_favorites_context(request))
    return context
