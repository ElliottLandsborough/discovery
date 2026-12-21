from django.contrib.auth.models import User
from rest_framework.exceptions import NotAuthenticated
from rest_framework.request import Request


def authenticated_user(request: Request) -> User:
    """The logged-in user making this API request.

    The API requires login (IsAuthenticated in settings.REST_FRAMEWORK), so
    request.user is always a real User by the time a view runs. This checks it
    rather than assuming it: if a view were ever opened up by mistake, it
    refuses the request instead of failing on an anonymous user.
    """
    user = request.user
    if not isinstance(user, User):
        raise NotAuthenticated
    return user
