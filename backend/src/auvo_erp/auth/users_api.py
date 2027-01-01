"""Benutzerverwaltung im aktuellen Mandanten: /api/users

Die Tabellen sind global (ohne RLS). Jede Abfrage hier MUSS daher ausdrücklich auf
`auth.tenant_id` eingeschränkt sein (über `memberships`).
"""

import uuid
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..access.models import GroupMember, RoleAssignment
from ..access.service import ensure_admin_remains
from ..audit.service import record
from ..deps import GlobalSession, actor_of
from ..mail.notify import notify_security, send_link_mail, send_tenant_invite
from ..mail.service import MailNotConfigured
from .deps import Auth, AuthContext
from .guards import (
    ensure_may_change,
    ensure_not_more_powerful,
    foreign_permissions,
    may_manage_account,
)
from .mfa import mfa_enabled, remove_mfa
from .models import Membership, User, UserMfa
from .schemas import (
    InviteOut,
    LinkOut,
    LinkRequest,
    UserDetail,
    UserInvite,
    UserItem,
    UserPatch,
)
from .service import (
    activation_path,
    expire_user_tokens,
    issue_user_token,
    now,
    revoke_sessions,
)

router = APIRouter(prefix="/users", tags=["Benutzer"])


def _event(
    session: AsyncSession,
    request: Request,
    auth: AuthContext,
    user: User,
    action: str,
    summary: str,
    changes: dict | None = None,
) -> None:
    record(
        session,
        tenant_id=auth.tenant_id,
        category="access",
        action=action,
        summary=summary,
        actor=actor_of(request, auth),
        entity_type="user",
        entity_id=user.id,
        changes=changes,
    )


def _item(user: User, membership: Membership, mfa: bool = False) -> UserItem:
    return UserItem(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        active=membership.is_active,
        activated=user.password_hash is not None,
        locked=bool(user.locked_until and user.locked_until > now()),
        mfa_enabled=mfa,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        pending=membership.accepted_at is None,
        invite_expires_at=membership.invite_expires_at if membership.accepted_at is None else None,
    )


async def _detail(
    session: AsyncSession, auth: AuthContext, user: User, membership: Membership
) -> UserDetail:
    item = _item(user, membership, await mfa_enabled(session, user.id))
    return UserDetail(
        **item.model_dump(),
        may_manage_account=await may_manage_account(session, auth, user),
        foreign_permissions=await foreign_permissions(session, auth, user),
    )


async def _member(
    session: AsyncSession, auth: AuthContext, user_id: uuid.UUID
) -> tuple[User, Membership]:
    row = (
        await session.execute(
            select(User, Membership)
            .join(Membership, Membership.user_id == User.id)
            .where(User.id == user_id, Membership.tenant_id == auth.tenant_id)
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Benutzer nicht gefunden")
    return row[0], row[1]


async def _link(
    session: AsyncSession, request: Request, user: User, created_by: uuid.UUID
) -> LinkOut:
    purpose = "activation" if user.password_hash is None else "password_reset"
    token, expires = await issue_user_token(
        session, request.app.state.settings, user.id, purpose, created_by
    )
    return LinkOut(path=activation_path(token), purpose=purpose, expires_at=expires)


async def _mail_link(
    session: AsyncSession, request: Request, auth: AuthContext, user: User, link: LinkOut
) -> bool:
    """Link per Mail an den Benutzer; False, wenn kein Mailkonto eingerichtet ist."""
    mail = await send_link_mail(
        session,
        request.app.state.settings,
        tenant_id=auth.tenant_id,
        user_id=user.id,
        email=user.email,
        user_name=user.display_name,
        purpose=link.purpose,
        path=link.path,
        expires=link.expires_at,
        inviter_name=auth.display_name,
        created_by=auth.user_id,
    )
    return mail is not None


@router.get("", response_model=list[UserItem])
async def list_users(auth: Auth, session: GlobalSession) -> list[UserItem]:
    rows = await session.execute(
        select(User, Membership)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.tenant_id == auth.tenant_id)
        .order_by(User.display_name)
    )
    rows = rows.all()
    with_mfa = set(
        (
            await session.scalars(
                select(UserMfa.user_id).where(
                    UserMfa.user_id.in_([u.id for u, _ in rows]), UserMfa.confirmed_at.is_not(None)
                )
            )
        ).all()
    )
    return [_item(u, m, u.id in with_mfa) for u, m in rows]


@router.post("", response_model=InviteOut, status_code=status.HTTP_201_CREATED)
async def invite_user(
    data: UserInvite, auth: Auth, session: GlobalSession, request: Request
) -> InviteOut:
    """Benutzer einladen.

    Neue Konten bekommen einen Link zum Einrichten. Bestehende Konten (auch aus anderen
    Mandanten) bekommen eine Einladung, die sie nach der Anmeldung annehmen müssen; bis
    dahin haben sie keinen Zugang und die Verwaltung keinen Zugriff auf das Konto.
    """
    settings = request.app.state.settings
    user = await session.scalar(select(User).where(User.email == data.email))
    pending = user is not None
    if user is None:
        user = User(email=data.email, display_name=data.display_name)
        session.add(user)
        await session.flush()
        # Neues Konto: gehört niemandem sonst, Zugang gilt sofort (Einrichtung per Link)
        membership = Membership(
            tenant_id=auth.tenant_id,
            user_id=user.id,
            invited_by=auth.user_id,
            accepted_at=now(),
        )
        session.add(membership)
    else:
        membership = await session.get(Membership, (auth.tenant_id, user.id))
        expires = now() + timedelta(days=settings.membership_invite_days)
        if membership is None:
            membership = Membership(
                tenant_id=auth.tenant_id,
                user_id=user.id,
                accepted_at=None,
                invite_expires_at=expires,
                invited_by=auth.user_id,
            )
            session.add(membership)
        elif membership.accepted_at is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Benutzer hat bereits Zugang zu diesem Mandanten"
            )
        elif membership.invite_expires_at and membership.invite_expires_at > now():
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Einladung läuft bereits und ist noch nicht angenommen"
            )
        else:  # abgelaufene Einladung erneuern
            membership.invite_expires_at = expires
            membership.invited_by = auth.user_id
            membership.is_active = True
    await session.flush()
    link = None
    mail_queued = False
    if pending:
        mail_queued = (
            await send_tenant_invite(
                session,
                settings,
                tenant_id=auth.tenant_id,
                user_id=user.id,
                email=user.email,
                user_name=user.display_name,
                inviter_name=auth.display_name,
                expires=membership.invite_expires_at,
                created_by=auth.user_id,
            )
            is not None
        )
    elif user.password_hash is None:
        link = await _link(session, request, user, auth.user_id)
        mail_queued = await _mail_link(session, request, auth, user, link)
        link.mail_queued = mail_queued
    _event(
        session,
        request,
        auth,
        user,
        "user.invited",
        f"{user.display_name} ({user.email}) eingeladen"
        + (", Konto bestand schon, Einladung muss angenommen werden" if pending else "")
        + (", Einladung per Mail" if mail_queued else ""),
    )
    await session.commit()
    await session.refresh(membership)
    await session.refresh(user)
    return InviteOut(
        user=_item(user, membership), link=link, mail_queued=mail_queued, pending=pending
    )


@router.get("/{user_id}", response_model=UserDetail)
async def get_user(user_id: uuid.UUID, auth: Auth, session: GlobalSession) -> UserDetail:
    user, membership = await _member(session, auth, user_id)
    return await _detail(session, auth, user, membership)


@router.patch("/{user_id}", response_model=UserDetail)
async def update_user(
    user_id: uuid.UUID, data: UserPatch, auth: Auth, request: Request, session: GlobalSession
) -> UserDetail:
    user, membership = await _member(session, auth, user_id)
    changes = data.model_dump(exclude_unset=True)
    account_change = any(
        changes.get(k) is not None and changes[k] != getattr(user, k)
        for k in ("email", "display_name")
    )
    if account_change:
        await ensure_may_change(session, auth, user)
    elif "active" in changes:
        await ensure_not_more_powerful(session, auth, user)
    diff: dict[str, list] = {}
    if "active" in changes and changes["active"] is not None:
        if bool(changes["active"]) != membership.is_active:
            diff["Zugang aktiv"] = [membership.is_active, bool(changes["active"])]
    for key, label in (("display_name", "Name"), ("email", "E-Mail")):
        if changes.get(key) is not None and changes[key] != getattr(user, key):
            diff[label] = [getattr(user, key), changes[key]]
    if "active" in changes:
        active = changes.pop("active")
        if not active and user.id == auth.user_id:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Du kannst dich nicht selbst sperren"
            )
        membership.is_active = bool(active)
        if not active:
            await ensure_admin_remains(session, auth.tenant_id)
            await revoke_sessions(session, user.id, tenant_id=auth.tenant_id)
    if "E-Mail" in diff:
        # Hinweis an die bisherige Adresse, bevor sie ersetzt ist; Links dorthin verfallen
        await expire_user_tokens(session, user.id)
        if user.password_hash is not None:
            await notify_security(
                session,
                request.app.state.settings,
                tenant_id=auth.tenant_id,
                user_id=user.id,
                email=user.email,
                user_name=user.display_name,
                change="E-Mail-Adresse deines Zugangs geändert",
                details=f"Du meldest dich ab jetzt mit {changes['email']} an.",
                at=now(),
                created_by=auth.user_id,
            )
    for key, value in changes.items():
        if value is not None:
            setattr(user, key, value)
    if diff:
        verb = (
            "gesperrt"
            if diff.get("Zugang aktiv") == [True, False]
            else "entsperrt"
            if diff.get("Zugang aktiv") == [False, True]
            else "geändert"
        )
        _event(session, request, auth, user, "user.updated", f"{user.display_name} {verb}", diff)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "E-Mail-Adresse wird bereits verwendet"
        ) from exc
    await session.refresh(user)
    await session.refresh(membership)
    return await _detail(session, auth, user, membership)


@router.post("/{user_id}/link", response_model=LinkOut)
async def new_link(
    user_id: uuid.UUID,
    auth: Auth,
    session: GlobalSession,
    request: Request,
    data: LinkRequest | None = None,
) -> LinkOut:
    """Neuer Einladungs- bzw. Passwort-Link (ersetzt ältere offene Links), auf Wunsch per Mail."""
    user, membership = await _member(session, auth, user_id)
    if membership.accepted_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Die Einladung ist noch nicht angenommen")
    await ensure_may_change(session, auth, user)
    link = await _link(session, request, user, auth.user_id)
    if data and data.send_mail:
        if not await _mail_link(session, request, auth, user, link):
            await session.rollback()
            raise MailNotConfigured("system")
        link.mail_queued = True
    kind = "Einladungslink" if link.purpose == "activation" else "Link für ein neues Passwort"
    _event(
        session,
        request,
        auth,
        user,
        "user.link",
        f"{kind} für {user.display_name} erzeugt"
        + (" und per Mail gesendet" if link.mail_queued else ""),
    )
    await session.commit()
    return link


@router.post("/{user_id}/revoke-sessions", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_user_sessions(
    user_id: uuid.UUID, auth: Auth, request: Request, session: GlobalSession
) -> None:
    """Alle Sitzungen des Benutzers in diesem Mandanten beenden."""
    user, _ = await _member(session, auth, user_id)
    await ensure_not_more_powerful(session, auth, user)
    await revoke_sessions(session, user.id, tenant_id=auth.tenant_id)
    _event(
        session,
        request,
        auth,
        user,
        "user.sessions_revoked",
        f"Sitzungen von {user.display_name} beendet",
    )
    await session.commit()


@router.post("/{user_id}/reset-mfa", status_code=status.HTTP_204_NO_CONTENT)
async def reset_mfa(
    user_id: uuid.UUID, auth: Auth, request: Request, session: GlobalSession
) -> None:
    """Zwei-Faktor zurücksetzen (Handy verloren). Beendet alle Sitzungen des Benutzers."""
    user, _ = await _member(session, auth, user_id)
    if user.id == auth.user_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Die eigene Zwei-Faktor-Anmeldung unter „Mein Konto“ ändern",
        )
    # Zwei-Faktor gilt für das ganze Konto: nur, wenn man es überall verwalten darf.
    # Dann dürfen auch die Sitzungen aller Mandanten enden.
    await ensure_may_change(session, auth, user)
    await remove_mfa(session, user.id)
    await revoke_sessions(session, user.id)
    await notify_security(
        session,
        request.app.state.settings,
        tenant_id=auth.tenant_id,
        user_id=user.id,
        email=user.email,
        user_name=user.display_name,
        change="Zwei-Faktor-Anmeldung zurückgesetzt",
        details=(
            f"Zurückgesetzt von {auth.display_name}. "
            "Bitte bei der nächsten Anmeldung neu einrichten."
        ),
        at=now(),
        created_by=auth.user_id,
    )
    _event(
        session,
        request,
        auth,
        user,
        "mfa.reset",
        f"Zwei-Faktor von {user.display_name} zurückgesetzt, alle Sitzungen beendet",
    )
    await session.commit()


@router.delete("/{user_id}/invitation", status_code=status.HTTP_204_NO_CONTENT)
async def withdraw_invitation(
    user_id: uuid.UUID, auth: Auth, request: Request, session: GlobalSession
) -> Response:
    """Offene Einladung zurückziehen (nur solange sie nicht angenommen ist)."""
    user, membership = await _member(session, auth, user_id)
    if membership.accepted_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Die Einladung ist schon angenommen; stattdessen sperren"
        )
    await remove_membership(session, auth.tenant_id, user.id)
    _event(
        session,
        request,
        auth,
        user,
        "user.invitation_withdrawn",
        f"Einladung von {user.display_name} ({user.email}) zurückgezogen",
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def remove_membership(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """Mitgliedschaft samt Rollen und Gruppen im Mandanten entfernen (ohne Commit)."""
    from ..tenants.service import set_tenant_now

    await set_tenant_now(session, tenant_id)
    await session.execute(delete(RoleAssignment).where(RoleAssignment.user_id == user_id))
    await session.execute(delete(GroupMember).where(GroupMember.user_id == user_id))
    await session.execute(
        delete(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == user_id)
    )
