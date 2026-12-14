"""Business rules for staff accounts (the «Сотрудники / Staff» page in admin.html).

Plain Python on purpose: no Django, no database. The API views in staff_views.py
gather the facts (who is calling, how many active owners there are) and ask these
functions what is allowed. Moving to FastAPI later means writing new views only;
this file stays as it is.

Every refusal raises RuleError with a stable `code` (for programs and tests),
an HTTP `status`, and a short Russian + English message for people.
"""
import re
import secrets
import string

# Roles stored in staff_roles.role. "editor" is shown as «Сотрудник / Staff».
ROLES = ("owner", "editor")
ROLE_ALIASES = {"staff": "editor"}  # what people may type/send instead

PASSWORD_MIN_LENGTH = 10
FULL_NAME_MAX_LENGTH = 150  # Django's User.first_name limit
EMAIL_MAX_LENGTH = 254

# Practical check, not the full RFC: one @, a dot in the domain, no spaces.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RuleError(Exception):
    def __init__(self, code, ru, en, status=400, field=None):
        super().__init__(en)
        self.code = code
        self.ru = ru
        self.en = en
        self.status = status
        self.field = field

    def as_dict(self):
        data = {"code": self.code, "detail": self.ru, "detail_en": self.en}
        if self.field:
            data["field"] = self.field
        return data


# ── Input ──

def clean_email(value):
    email = str(value or "").strip().lower()
    if not email or len(email) > EMAIL_MAX_LENGTH or not _EMAIL_RE.match(email):
        raise RuleError("BAD_EMAIL", "Неверный email.", "Invalid email address.", field="email")
    return email


def clean_full_name(value):
    name = " ".join(str(value or "").split())
    if not name:
        raise RuleError("NAME_REQUIRED", "Укажите имя и фамилию.", "Enter the full name.", field="full_name")
    if len(name) > FULL_NAME_MAX_LENGTH:
        raise RuleError("NAME_TOO_LONG", "Имя слишком длинное.", "The name is too long.", field="full_name")
    return name


def clean_role(value):
    role = str(value or "").strip().lower()
    role = ROLE_ALIASES.get(role, role)
    if role not in ROLES:
        raise RuleError("BAD_ROLE", "Роль должна быть «Сотрудник» или «Владелец».",
                        "Role must be staff or owner.", field="role")
    return role


def clean_password(value, email="", full_name=""):
    """Strength rules (the server also runs Django's common-password list on top)."""
    pw = str(value or "")
    problems_ru, problems_en = [], []
    if len(pw) < PASSWORD_MIN_LENGTH:
        problems_ru.append(f"не короче {PASSWORD_MIN_LENGTH} символов")
        problems_en.append(f"at least {PASSWORD_MIN_LENGTH} characters")
    if not re.search(r"[a-z]", pw) or not re.search(r"[A-Z]", pw):
        problems_ru.append("строчные и заглавные латинские буквы")
        problems_en.append("lower- and upper-case letters")
    if not re.search(r"\d", pw):
        problems_ru.append("хотя бы одна цифра")
        problems_en.append("at least one digit")
    if pw != pw.strip():
        problems_ru.append("без пробелов в начале и в конце")
        problems_en.append("no spaces at the start or end")
    local = email.split("@")[0].lower() if email else ""
    if local and len(local) >= 4 and local in pw.lower():
        problems_ru.append("не должен содержать email")
        problems_en.append("must not contain the email")
    if problems_ru:
        raise RuleError("WEAK_PASSWORD", "Слабый пароль: " + "; ".join(problems_ru) + ".",
                        "Weak password: " + "; ".join(problems_en) + ".", field="password")
    return pw


def generate_password(length=14):
    """Strong random password (the admin page makes its own in the browser; same rules)."""
    alphabet = string.ascii_letters + string.digits + "-_!@#%"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        try:
            return clean_password(pw)
        except RuleError:
            continue


# ── Who may do what ──

def require_owner(caller_role):
    if caller_role != "owner":
        raise RuleError("OWNER_ONLY", "Управлять сотрудниками может только владелец.",
                        "Only an owner can manage staff.", status=403)


def check_change(*, target_is_active_owner, new_role, new_active, active_owner_count, deleting=False):
    """Refuse anything that would leave the centre without an active owner.

    target_is_active_owner: the account being changed is an owner today and is active.
    new_role / new_active: what it will be after the change (ignored when deleting).
    active_owner_count: active owners right now, the target included.
    """
    if not target_is_active_owner:
        return
    stays_owner = (not deleting) and new_role == "owner" and new_active
    if not stays_owner and active_owner_count <= 1:
        raise RuleError(
            "LAST_OWNER",
            "Это последний владелец. Сначала назначьте другого владельца.",
            "This is the last owner. Make someone else an owner first.",
            status=409,
        )


def check_not_superuser(is_superuser):
    """Django superusers are managed only in /api/django-admin/ (a safety net, never locked out here)."""
    if is_superuser:
        raise RuleError(
            "SUPERUSER",
            "Это главный аккаунт (суперпользователь). Его можно менять только в Django admin.",
            "This is a superuser account. Change it in Django admin only.",
            status=409,
        )
