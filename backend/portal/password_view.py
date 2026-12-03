"""Readable copies of mock-exam students' passwords, for the admin panel.

The owner asked to see students' passwords in admin.html. Django itself still keeps
only the hash (that is what login checks). This module keeps a second, *encrypted*
copy on Profile.password_view so an owner can read it:

- Encrypted with Fernet (AES + HMAC). The key comes from PASSWORD_VIEW_KEY, or from
  DJANGO_SECRET_KEY if that is not set, so a copy of the database alone reveals nothing.
  Changing the key makes the stored copies unreadable (they show as unknown).
- Only staff with the owner role can read it, one student at a time
  (GET /api/admin/exam-registrations/<id>/password/). It is never part of a list.
- A copy is only shown if it still matches the real password; after a password change
  elsewhere it shows as unknown until the student's next mock sign-up or portal login.
"""
import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    secret = os.environ.get("PASSWORD_VIEW_KEY") or settings.SECRET_KEY
    key = hashlib.sha256(("student-password-view:" + secret).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def remember_password(profile, raw_password):
    """Store an encrypted copy. Call only with a password that was just accepted."""
    profile.password_view = _fernet().encrypt(raw_password.encode()).decode()
    profile.save(update_fields=["password_view"])


def read_password(profile):
    """The student's current password, or None if unknown."""
    if not profile or not profile.password_view:
        return None
    try:
        raw = _fernet().decrypt(profile.password_view.encode()).decode()
    except InvalidToken:
        return None
    return raw if profile.user.check_password(raw) else None
