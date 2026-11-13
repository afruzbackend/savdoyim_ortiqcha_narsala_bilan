"""API tokeni muddati: DRF tokeni o'zi hech qachon eskirmaydi — yo'qolgan yoki sotilgan telefonda
abadiy ishlab qoladi. Bu yerda token `API_TOKEN_KUN` kundan keyin bekor bo'ladi va ilova qayta login so'raydi."""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework import exceptions
from rest_framework.authentication import TokenAuthentication


def token_muddati():
    return timedelta(days=getattr(settings, 'API_TOKEN_KUN', 30))


class MuddatliToken(TokenAuthentication):
    def authenticate_credentials(self, key):
        user, token = super().authenticate_credentials(key)
        if token.created < timezone.now() - token_muddati():
            token.delete()
            raise exceptions.AuthenticationFailed("Sessiya muddati tugagan. Qaytadan kiring.")
        return user, token
