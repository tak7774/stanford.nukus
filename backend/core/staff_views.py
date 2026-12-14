"""Owner-only API for staff accounts: /api/admin/staff/...

The rules (who may do what, input checks, "never remove the last owner") live in
staff_rules.py. This file only reads and writes the database.

A staff account = a Django user (login: email + password) + a row in staff_roles
(email → owner/editor). "Disabled" = User.is_active is False: login is refused and
open sessions stop working at the next request.
"""
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from . import staff_rules as rules
from .models import StaffRole
from .permissions import get_role


def _users_by_email():
    User = get_user_model()
    found = {}
    for u in User.objects.exclude(email="").order_by("id"):
        found.setdefault(u.email.strip().lower(), u)
    return found


def _entry(row, user, me):
    """The only fields the API ever returns about a staff member (no hashes, no tokens)."""
    email = (row.email if row else user.email).strip().lower()
    return {
        "id": row.id if row else None,
        "full_name": (user.get_full_name() if user else "") or "",
        "email": email,
        "role": row.role if row else "owner",
        "is_active": bool(user and user.is_active),
        "has_account": user is not None,
        "is_superuser": bool(user and user.is_superuser),
        "is_you": bool(user and me and user.pk == me.pk),
        "created_at": (row.created_at if row else user.date_joined),
        "last_login": user.last_login if user else None,
    }


def _active_owner_count():
    users = _users_by_email()
    rows = {r.email.strip().lower(): r.role for r in StaffRole.objects.all() if r.email}
    count = 0
    for email, user in users.items():
        if not user.is_active:
            continue
        role = rows.get(email)
        if role == "owner" or (role is None and user.is_superuser):
            count += 1
    return count


def _error(err):
    return Response(err.as_dict(), status=err.status)


def _check_owner(request):
    rules.require_owner(get_role(request.user))


def _strong_password(password, email, full_name):
    """Our rules first, then Django's list of common passwords."""
    rules.clean_password(password, email=email, full_name=full_name)
    User = get_user_model()
    try:
        validate_password(password, user=User(username=email, email=email, first_name=full_name))
    except DjangoValidationError as e:
        raise rules.RuleError("WEAK_PASSWORD", "Слабый пароль: " + " ".join(e.messages),
                              "Weak password: " + " ".join(e.messages), field="password")
    return password


def _lock_staff_table():
    """Inside a transaction: lock staff_roles so two owners cannot demote each other at once."""
    list(StaffRole.objects.select_for_update().values_list("id", flat=True))


def _target(pk):
    row = get_object_or_404(StaffRole, pk=pk)
    user = _users_by_email().get((row.email or "").strip().lower())
    return row, user


class StaffList(APIView):
    """GET  /api/admin/staff/  → list (owner only)
    POST /api/admin/staff/  {full_name, email, password, role} → new account (owner only)"""

    def get(self, request):
        try:
            _check_owner(request)
        except rules.RuleError as e:
            return _error(e)
        users = _users_by_email()
        listed = set()
        out = []
        for row in StaffRole.objects.order_by("created_at", "id"):
            email = (row.email or "").strip().lower()
            if not email or email in listed:
                continue
            listed.add(email)
            out.append(_entry(row, users.get(email), request.user))
        # Superusers without a staff_roles row are owners too: show them (read-only).
        for email, user in users.items():
            if user.is_superuser and email not in listed:
                out.append(_entry(None, user, request.user))
        response = Response(out)
        response["Cache-Control"] = "no-store"
        return response

    def post(self, request):
        try:
            _check_owner(request)
            d = request.data
            full_name = rules.clean_full_name(d.get("full_name"))
            email = rules.clean_email(d.get("email"))
            role = rules.clean_role(d.get("role"))
            password = _strong_password(d.get("password"), email, full_name)
        except rules.RuleError as e:
            return _error(e)

        User = get_user_model()
        with transaction.atomic():
            _lock_staff_table()
            if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
                return _error(rules.RuleError("EMAIL_TAKEN", "Аккаунт с таким email уже есть.",
                                              "An account with this email already exists.", status=409, field="email"))
            user = User.objects.create_user(username=email, email=email, password=password, first_name=full_name)
            # An old staff_roles row without an account is reused, not duplicated.
            row = StaffRole.objects.filter(email__iexact=email).order_by("id").first()
            if row:
                row.email, row.role = email, role
                row.save(update_fields=["email", "role"])
            else:
                row = StaffRole.objects.create(email=email, role=role)
        return Response(_entry(row, user, request.user), status=201)


class StaffDetail(APIView):
    """PATCH  /api/admin/staff/<id>/ {role?, is_active?}
    DELETE /api/admin/staff/<id>/ {confirm_email}  (owner only)"""

    def patch(self, request, pk):
        try:
            _check_owner(request)
            with transaction.atomic():
                _lock_staff_table()
                row, user = _target(pk)
                rules.check_not_superuser(user and user.is_superuser)
                d = request.data
                new_role = rules.clean_role(d["role"]) if "role" in d else row.role
                if "is_active" in d:
                    if not isinstance(d["is_active"], bool):
                        raise rules.RuleError("BAD_STATUS", "Неверный статус.", "Invalid status.", field="is_active")
                    if user is None:
                        raise rules.RuleError("NO_ACCOUNT", "У этой записи нет аккаунта.",
                                              "This entry has no login account.", status=409)
                    new_active = d["is_active"]
                else:
                    new_active = bool(user and user.is_active)
                rules.check_change(
                    target_is_active_owner=bool(user and user.is_active and row.role == "owner"),
                    new_role=new_role,
                    new_active=new_active,
                    active_owner_count=_active_owner_count(),
                )
                if new_role != row.role:
                    row.role = new_role
                    row.save(update_fields=["role"])
                if user is not None and new_active != user.is_active:
                    user.is_active = new_active
                    user.save(update_fields=["is_active"])
        except rules.RuleError as e:
            return _error(e)
        return Response(_entry(row, user, request.user))

    def delete(self, request, pk):
        try:
            _check_owner(request)
            with transaction.atomic():
                _lock_staff_table()
                row, user = _target(pk)
                rules.check_not_superuser(user and user.is_superuser)
                confirm = str(request.data.get("confirm_email", "")).strip().lower()
                if confirm != (row.email or "").strip().lower():
                    raise rules.RuleError("CONFIRM_REQUIRED", "Подтвердите удаление: введите email сотрудника.",
                                          "Confirm the delete by typing the staff member's email.")
                rules.check_change(
                    target_is_active_owner=bool(user and user.is_active and row.role == "owner"),
                    new_role=None, new_active=False,
                    active_owner_count=_active_owner_count(), deleting=True,
                )
                if user is not None:
                    user.delete()
                row.delete()
        except rules.RuleError as e:
            return _error(e)
        return Response(status=204)


class StaffPassword(APIView):
    """POST /api/admin/staff/<id>/password/ {password} → new password (owner only).
    The person's open sessions end (Django ties sessions to the password)."""

    def post(self, request, pk):
        try:
            _check_owner(request)
            row, user = _target(pk)
            rules.check_not_superuser(user and user.is_superuser)
            if user is None:
                raise rules.RuleError("NO_ACCOUNT", "У этой записи нет аккаунта.",
                                      "This entry has no login account.", status=409)
            password = _strong_password(request.data.get("password"), row.email or "", user.get_full_name())
            user.set_password(password)
            user.save(update_fields=["password"])
            if user.pk == request.user.pk:
                update_session_auth_hash(request, user)  # resetting your own password keeps you logged in
        except rules.RuleError as e:
            return _error(e)
        response = Response({"ok": True})
        response["Cache-Control"] = "no-store"
        return response
