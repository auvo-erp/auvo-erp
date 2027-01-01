"""API-Schemas für Anmeldung, Konto und Benutzerverwaltung."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class LoginIn(_Base):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    remember: bool = False
    # Kurzname des Mandanten; leer = zuletzt benutzter bzw. erster
    tenant: str | None = Field(None, max_length=50)


class TenantOut(_Base):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    slug: str


class MeUser(_Base):
    id: uuid.UUID
    email: str
    display_name: str


class MfaInfo(_Base):
    # ok | pending (Code fehlt noch) | setup (Pflicht, aber nicht eingerichtet)
    state: Literal["ok", "pending", "setup"]
    enabled: bool
    required: bool
    recovery_codes_left: int


class MeOut(_Base):
    user: MeUser
    tenant: TenantOut
    tenants: list[TenantOut]
    permissions: list[str]
    mfa: MfaInfo
    # im Mandanten aktive Module (Frontend blendet Seiten der übrigen aus)
    modules: list[str] = []


class LoginOut(_Base):
    # mfa_required / mfa_setup_required: zweiter Schritt nötig (Zwei-Faktor)
    status: Literal["ok", "mfa_required", "mfa_setup_required"]
    me: MeOut | None = None


class SwitchTenantIn(_Base):
    tenant_id: uuid.UUID


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class ActivationInfo(_Base):
    email: str
    display_name: str
    purpose: Literal["activation", "password_reset"]


class ActivationTokenIn(BaseModel):
    token: str = Field(min_length=1, max_length=100)


class ActivationIn(ActivationTokenIn):
    password: str = Field(min_length=1, max_length=256)


# ---------- Benutzerverwaltung ----------


class UserItem(_Base):
    id: uuid.UUID
    email: str
    display_name: str
    # Zugang zu diesem Mandanten aktiv
    active: bool
    # Einladung angenommen (Passwort gesetzt)
    activated: bool
    locked: bool
    mfa_enabled: bool
    last_login_at: datetime | None
    created_at: datetime
    # Bestehendes Konto eingeladen, Einladung noch nicht angenommen
    pending: bool = False
    invite_expires_at: datetime | None = None


class UserDetail(UserItem):
    # Darf die Verwaltung Passwort, E-Mail und Zwei-Faktor ändern? (Konto in weiteren Mandanten)
    may_manage_account: bool
    # Rechte des Benutzers, die man selbst nicht hat (dann keine Zugangsänderungen)
    foreign_permissions: list[str]


class InvitationOut(_Base):
    tenant_id: uuid.UUID
    tenant_name: str
    invited_by: str | None
    expires_at: datetime


class UserInvite(_Base):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=200)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class UserPatch(_Base):
    email: EmailStr | None = None
    display_name: str | None = Field(None, min_length=1, max_length=200)
    active: bool | None = None

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str | None) -> str | None:
        return v.lower() if v else v


class LinkOut(_Base):
    """Einmal-Link zum Weitergeben (bis zum Mailversand). Wird nur einmal angezeigt."""

    path: str
    purpose: Literal["activation", "password_reset"]
    expires_at: datetime
    # Mail in den Postausgang gelegt
    mail_queued: bool = False


class InviteOut(_Base):
    user: UserItem
    # Leer, wenn der Benutzer schon ein Passwort hat (Zugang zu weiterem Mandanten)
    link: LinkOut | None
    mail_queued: bool = False
    # Konto bestand schon: Einladung muss angenommen werden
    pending: bool = False


class PasswordForgotIn(_Base):
    email: str = Field(min_length=3, max_length=254)


class LinkRequest(_Base):
    # Link zusätzlich per Mail an den Benutzer senden
    send_mail: bool = False


class MfaCodeIn(_Base):
    code: str = Field(min_length=6, max_length=20)


class MfaSetupOut(_Base):
    # Zum Abtippen, falls der QR-Code nicht gescannt werden kann
    secret: str
    uri: str
    qr_svg: str


class RecoveryCodesOut(_Base):
    codes: list[str]


class MfaDisableIn(_Base):
    password: str = Field(max_length=256)


class SessionOut(_Base):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime
    ip: str | None
    user_agent: str | None
    remember: bool
    current: bool
