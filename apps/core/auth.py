from mozilla_django_oidc.auth import OIDCAuthenticationBackend
from django.contrib.auth import get_user_model
from core.models import SovereignIdentityProfile

User = get_user_model()


class MyOIDCAuthenticationBackend(OIDCAuthenticationBackend):
    def create_user(self, claims):
        did_string = claims.get('sub')
        username = did_string.split(':')[-1][:15] if ':' in did_string else did_string[:15]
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
            decentralized_identifier=did_string,
            nostr_public_key=nostr_pubkey,
            is_verified_driver=claims.get('is_driver', False)
        )

        return user

    def update_user(self, user, claims):
        profile, created = SovereignIdentityProfile.objects.get_or_create(
            user=user,
            defaults={'decentralized_identifier': claims.get('sub')}
        )
        if 'nostr_pubkey' in claims:
            profile.nostr_public_key = claims['nostr_pubkey']
        profile.is_verified_driver = claims.get('is_driver', profile.is_verified_driver)
        profile.save()

        return user
