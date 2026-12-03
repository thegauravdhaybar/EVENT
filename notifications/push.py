"""
Push notifications through Firebase Cloud Messaging (FCM): Android, iOS and web.

Turned off while FCM_CREDENTIALS_FILE is empty. Setup steps are in README.md
("Firebase push notifications"). In short:
  1. Firebase console -> Project settings -> Service accounts -> Generate new private key
  2. Save the JSON on the server (NOT in Git) and set FCM_CREDENTIALS_FILE to its path
  3. firebase-admin is already in requirements.txt
To use another push provider, replace this file only.
"""
import logging

from django.conf import settings

from .models import DeviceToken

logger = logging.getLogger(__name__)

# Firebase accepts at most 500 tokens in one multicast call.
TOKENS_PER_CALL = 500

_firebase_app = None


def _get_firebase():
    global _firebase_app
    import firebase_admin
    from firebase_admin import credentials

    if _firebase_app is None:
        try:
            _firebase_app = firebase_admin.get_app()
        except ValueError:
            _firebase_app = firebase_admin.initialize_app(credentials.Certificate(settings.FCM_CREDENTIALS_FILE))
    return _firebase_app


def _send(tokens, *, title, body, data):
    """
    Send one message to these DeviceToken rows. Returns how many devices got it.
    Raises if Firebase cannot be reached, so the caller can try again later.
    """
    from firebase_admin import messaging

    app = _get_firebase()
    data = {key: str(value) for key, value in (data or {}).items()}
    delivered = 0
    for start in range(0, len(tokens), TOKENS_PER_CALL):
        group = tokens[start:start + TOKENS_PER_CALL]
        message = messaging.MulticastMessage(
            tokens=[device.token for device in group],
            notification=messaging.Notification(title=title, body=(body or "")[:200]),
            data=data,
            android=messaging.AndroidConfig(priority="high"),
            apns=messaging.APNSConfig(payload=messaging.APNSPayload(aps=messaging.Aps(sound="default"))),
            webpush=messaging.WebpushConfig(
                notification=messaging.WebpushNotification(title=title, body=(body or "")[:200]),
            ),
        )
        response = messaging.send_each_for_multicast(message, app=app)
        delivered += response.success_count

        # Apps that were uninstalled / tokens that are no longer valid: stop sending to them.
        dead = [
            device.pk for device, result in zip(group, response.responses)
            if not result.success and isinstance(
                result.exception, (messaging.UnregisteredError, messaging.SenderIdMismatchError)
            )
        ]
        if dead:
            DeviceToken.objects.filter(pk__in=dead).update(is_active=False)
    return delivered


def send_push(notification):
    """Send one saved notification to every active device of its user. Returns how many devices got it."""
    if not settings.FCM_CREDENTIALS_FILE:
        return 0
    tokens = list(DeviceToken.objects.filter(user_id=notification.user_id, is_active=True))
    if not tokens:
        return 0
    return _send(
        tokens,
        title=notification.title,
        body=notification.body,
        data={"kind": notification.kind, "notification_id": notification.pk, **(notification.data or {})},
    )


def send_push_to_users(user_ids, *, title, body, data=None):
    """
    One message to many users (broadcast). Returns how many devices got it,
    or None when push is turned off.
    """
    if not settings.FCM_CREDENTIALS_FILE:
        return None
    tokens = list(DeviceToken.objects.filter(user_id__in=user_ids, is_active=True))
    if not tokens:
        return 0
    return _send(tokens, title=title, body=body, data=data)
