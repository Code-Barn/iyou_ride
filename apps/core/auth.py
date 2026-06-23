import environ
from mozilla_django_oidc.auth import OIDCAuthenticationBackend
from django.contrib.auth import get_user_model
from core.models import SovereignIdentityProfile

User = get_user_model()
env = environ.Env()


class MyOIDCAuthenticationBackend(OIDCAuthenticationBackend):
    def create_user(self, claims):
        username = claims.get('sub')
        email = claims.get('email', f"{username}@iyou.me")

        user = User.objects.create_user(
            username=username,
            email=email
        )
        user.set_unusable_password()
        user.save()

        nostr_pubkey = claims.get('nostr_pubkey', None)

        SovereignIdentityProfile.objects.create(
            user=user,
            decentralized_identifier=username,
            nostr_public_key=nostr_pubkey,
            is_verified_driver=claims.get('is_driver', False)
        )

        return self._evaluate_admin_elevation(user)

    def update_user(self, user, claims):
        profile, created = SovereignIdentityProfile.objects.get_or_create(
            user=user,
            defaults={'decentralized_identifier': claims.get('sub')}
        )
        if 'nostr_pubkey' in claims:
            profile.nostr_public_key = claims['nostr_pubkey']
        profile.is_verified_driver = claims.get('is_driver', profile.is_verified_driver)
        profile.save()

        return self._evaluate_admin_elevation(user)

    def _evaluate_admin_elevation(self, user):
        if not user or user.is_anonymous:
            return user
        master_admin_did = env.str("ADMIN_DID", default="")
        if master_admin_did and user.username == master_admin_did:
            user.is_staff = True
            user.is_superuser = True
        user.save()
        return user
