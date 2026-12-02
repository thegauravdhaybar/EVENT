"""
Mobile push through Firebase Cloud Messaging (FCM).

Turned off while FCM_CREDENTIALS_FILE is empty. To turn it on:
  1. Firebase console -> Project settings -> Service accounts -> Generate new private key
  2. Save the JSON on the server (NOT in Git) and set FCM_CREDENTIALS_FILE to its path
  3. pip install firebase-admin
To use another push provider, replace send_push() only.
"""
import logging

from django.conf import settings

from .models import DeviceToken

logger = logging.getLogger(__name__)

_firebase_app = None


def _get_firebase():
    global _firebase_app
    import firebase_admin
    from firebase_admin import credentials

    if _firebase_app is None:
        _firebase_app = firebase_admin.initialize_app(credentials.Certificate(settings.FCM_CREDENTIALS_FILE))
    return _firebase_app


def send_push(notification):
    """Send to every active device of the user. Returns how many devices got it."""
    if not settings.FCM_CREDENTIALS_FILE:
        return 0
    tokens = list(DeviceToken.objects.filter(user_id=notification.user_id, is_active=True))
    if not tokens:
        return 0
    try:
        from firebase_admin import messaging

        app = _get_firebase()
    except ImportError:
        logger.warning("FCM_CREDENTIALS_FILE is set but firebase-admin is not installed.")
        return 0

    message = messaging.MulticastMessage(
        tokens=[device.token for device in tokens],
        notification=messaging.Notification(title=notification.title, body=notification.body[:200]),
        data={"kind": notification.kind, "notification_id": str(notification.pk),
              **{key: str(value) for key, value in notification.data.items()}},
    )
    response = messaging.send_each_for_multicast(message, app=app)

    # Phones that uninstalled the app give "unregistered": stop sending to them.
    dead = [
        device.pk for device, result in zip(tokens, response.responses)
        if not result.success and isinstance(result.exception, messaging.UnregisteredError)
    ]
    if dead:
        DeviceToken.objects.filter(pk__in=dead).update(is_active=False)
    return response.success_count
