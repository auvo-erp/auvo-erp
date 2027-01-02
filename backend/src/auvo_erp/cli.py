"""Kommandozeile für Verwaltungsaufgaben: `uv run auvo-erp --help`."""

import argparse
import asyncio
import functools
import getpass
import sys
from collections.abc import Awaitable, Callable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .access.service import grant_admin
from .audit.service import CLI_ACTOR, record
from .auth.models import Membership, User
from .auth.passwords import password_problem
from .auth.service import (
    expire_user_tokens,
    normalize_email,
    revoke_sessions,
    set_password,
    user_tenants,
)
from .config import get_settings
from .db import make_engine, make_sessionmaker
from .tenants import Tenant, create_tenant


class CliError(Exception):
    """Fehler mit verständlicher Meldung für die Kommandozeile."""


async def _with_session(
    fn: Callable[[AsyncSession], Awaitable[None]], *, owner: bool = False
) -> None:
    settings = get_settings()
    engine = make_engine(settings.owner_database_url if owner else settings.database_url)
    try:
        async with make_sessionmaker(engine)() as session:
            session.info["audit_actor"] = CLI_ACTOR
            await fn(session)
    finally:
        await engine.dispose()


async def _user_event(session: AsyncSession, user: User, action: str, summary: str) -> None:
    """Ereignis in jedem Mandanten des Benutzers protokollieren (Akteur: Kommandozeile)."""
    for tenant in await user_tenants(session, user.id):
        record(
            session,
            tenant_id=tenant.id,
            category="access",
            action=action,
            summary=summary,
            actor=CLI_ACTOR,
            entity_type="user",
            entity_id=user.id,
        )


async def _tenant_by_slug(session: AsyncSession, slug: str) -> Tenant:
    tenant = await session.scalar(select(Tenant).where(Tenant.slug == slug))
    if tenant is None:
        raise CliError(f"Mandant '{slug}' nicht gefunden")
    return tenant


# ---------- Mandanten ----------


async def tenant_list(session: AsyncSession, _args) -> None:
    for t in await session.scalars(select(Tenant).order_by(Tenant.slug)):
        status = " (archiviert)" if t.archived_at else ""
        print(f"{t.slug:20} {t.name}{status}")


async def tenant_create(session: AsyncSession, args) -> None:
    try:
        tenant = await create_tenant(session, args.name, args.slug)
        await session.commit()
    except IntegrityError as exc:
        raise CliError(f"Kurzname '{args.slug}' ist vergeben oder ungültig (a-z, 0-9, -)") from exc
    print(f"Mandant angelegt: {tenant.slug} – {tenant.name}")


async def tenant_rename(session: AsyncSession, args) -> None:
    tenant = await _tenant_by_slug(session, args.slug)
    tenant.name = args.name
    await session.commit()
    print(f"Mandant umbenannt: {tenant.slug} – {tenant.name}")


# ---------- Benutzer ----------


def _read_password(args, email: str) -> str:
    """Passwort zweimal verdeckt abfragen oder mit --password-stdin aus der Eingabe lesen."""
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Neues Passwort: ")
        if getpass.getpass("Wiederholen: ") != password:
            raise CliError("Die Passwörter stimmen nicht überein")
    if problem := password_problem(password, email):
        raise CliError(problem)
    return password


async def _user_by_email(session: AsyncSession, email: str) -> User:
    user = await session.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None:
        raise CliError(f"Benutzer '{email}' nicht gefunden")
    return user


async def user_create_admin(session: AsyncSession, args) -> None:
    """Ersten Administrator anlegen bzw. einem Konto Admin-Zugang zu einem Mandanten geben."""
    tenant = await _tenant_by_slug(session, args.tenant)
    email = normalize_email(args.email)
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, display_name=args.name)
        session.add(user)
        await session.flush()
    if user.password_hash is None or args.set_password:
        set_password(user, _read_password(args, email))
    membership = await session.get(Membership, (tenant.id, user.id))
    if membership is None:
        session.add(Membership(tenant_id=tenant.id, user_id=user.id, accepted_at=func.now()))
    else:
        membership.is_active = True
        if membership.accepted_at is None:  # offene Einladung: per Kommandozeile annehmen
            membership.accepted_at = func.now()
            membership.invite_expires_at = None
    await session.flush()
    await grant_admin(session, tenant.id, user.id)
    record(
        session,
        tenant_id=tenant.id,
        category="access",
        action="user.admin_granted",
        summary=f"{user.display_name} ({user.email}) als Administrator eingerichtet",
        actor=CLI_ACTOR,
        entity_type="user",
        entity_id=user.id,
    )
    await session.commit()
    print(f"Administrator {user.email} im Mandanten '{tenant.slug}' eingerichtet")


async def user_set_password(session: AsyncSession, args) -> None:
    user = await _user_by_email(session, args.email)
    set_password(user, _read_password(args, user.email))
    await expire_user_tokens(session, user.id)
    await revoke_sessions(session, user.id)
    await _user_event(
        session, user, "password.set", f"Passwort von {user.display_name} neu gesetzt"
    )
    await session.commit()
    print(f"Passwort für {user.email} gesetzt, alle Sitzungen beendet")


async def user_unlock(session: AsyncSession, args) -> None:
    user = await _user_by_email(session, args.email)
    user.failed_logins = 0
    user.locked_until = None
    await _user_event(session, user, "user.unlocked", f"Sperre von {user.display_name} aufgehoben")
    await session.commit()
    print(f"Sperre für {user.email} aufgehoben")


async def user_reset_mfa(session: AsyncSession, args) -> None:
    """Notfall, z. B. Handy verloren und keine Wiederherstellungscodes."""
    from .auth.mfa import remove_mfa

    user = await _user_by_email(session, args.email)
    await remove_mfa(session, user.id)
    await revoke_sessions(session, user.id)
    await _user_event(
        session, user, "mfa.reset", f"Zwei-Faktor von {user.display_name} zurückgesetzt"
    )
    await session.commit()
    print(f"Zwei-Faktor für {user.email} zurückgesetzt; bei der nächsten Anmeldung neu einrichten")


async def user_list(session: AsyncSession, _args) -> None:
    rows = await session.execute(
        select(User.email, User.display_name, User.is_active, Tenant.slug)
        .outerjoin(Membership, Membership.user_id == User.id)
        .outerjoin(Tenant, Tenant.id == Membership.tenant_id)
        .order_by(User.email, Tenant.slug)
    )
    for email, name, active, slug in rows.all():
        flag = "" if active else " (gesperrt)"
        print(f"{email:40} {name:30} {slug or '-'}{flag}")


async def audit_purge(session: AsyncSession, args) -> None:
    from .audit.service import purge
    from .config import get_settings

    settings = get_settings()
    count = await purge(
        session,
        login_months=settings.audit_login_months,
        change_years=settings.audit_change_years,
    )
    await session.commit()
    print(
        f"{count} Einträge gelöscht (Anmeldungen älter als {settings.audit_login_months} "
        f"Monate, Änderungen älter als {settings.audit_change_years} Jahre)"
    )


def build_parser(module_commands: dict | None = None) -> argparse.ArgumentParser:
    """module_commands: Befehle der Module (`modules.commands.COMMANDS`), wenn geladen."""
    parser = argparse.ArgumentParser(
        prog="auvo-erp",
        description="AuVo ERP – Verwaltung",
        epilog="Befehle der Module: auvo-erp <modul> --help (z. B. auvo-erp shop --help)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    tenant = sub.add_parser("tenant", help="Mandanten verwalten").add_subparsers(
        dest="action", required=True
    )
    tenant.add_parser("list", help="Mandanten auflisten").set_defaults(fn=tenant_list)
    p = tenant.add_parser("create", help="Mandanten anlegen")
    p.add_argument("slug", help="Kurzname, z. B. 'mein-betrieb'")
    p.add_argument("name", help="Name, z. B. 'Mein Betrieb GmbH'")
    p.set_defaults(fn=tenant_create)
    p = tenant.add_parser("rename", help="Mandanten umbenennen")
    p.add_argument("slug")
    p.add_argument("name")
    p.set_defaults(fn=tenant_rename)

    user = sub.add_parser("user", help="Benutzer verwalten").add_subparsers(
        dest="action", required=True
    )
    p = user.add_parser("create-admin", help="Administrator anlegen (erster Zugang)")
    p.add_argument("email")
    p.add_argument("name", help="Anzeigename")
    p.add_argument("--tenant", default="standard", help="Kurzname des Mandanten")
    p.add_argument("--set-password", action="store_true", help="Passwort neu setzen")
    p.add_argument("--password-stdin", action="store_true", help="Passwort aus der Eingabe")
    p.set_defaults(fn=user_create_admin)
    p = user.add_parser("set-password", help="Passwort setzen und alle Sitzungen beenden")
    p.add_argument("email")
    p.add_argument("--password-stdin", action="store_true")
    p.set_defaults(fn=user_set_password)
    p = user.add_parser("unlock", help="Sperre nach Fehlversuchen aufheben")
    p.add_argument("email")
    p.set_defaults(fn=user_unlock)
    p = user.add_parser("reset-mfa", help="Zwei-Faktor zurücksetzen und Sitzungen beenden")
    p.add_argument("email")
    p.set_defaults(fn=user_reset_mfa)
    user.add_parser("list", help="Benutzer auflisten").set_defaults(fn=user_list)
    audit = sub.add_parser("audit", help="Audit-Log").add_subparsers(dest="action", required=True)
    audit.add_parser(
        "purge", help="Einträge nach Ablauf der Aufbewahrungsfristen löschen"
    ).set_defaults(fn=audit_purge, owner=True)
    mail = sub.add_parser("mail", help="E-Mail").add_subparsers(dest="action", required=True)
    mail.add_parser(
        "purge", help="Gesendete Mails nach Ablauf der Aufbewahrungsfristen löschen"
    ).set_defaults(global_fn=mail_purge_cmd, owner=True)
    sub.add_parser(
        "worker",
        help="Hintergrund-Worker: Postausgang senden, Aufgaben der Module (läuft bis zum Beenden)",
    ).set_defaults(global_fn=run_worker_cmd)
    p = sub.add_parser(
        "purge",
        help="Alles nach Fristen aufräumen (Audit-Log, Mails, Briefe, Module), für den Timer",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="nur zählen, nichts löschen (Aufräumläufe der Module; der Kern wird übersprungen)",
    )
    p.set_defaults(global_fn=purge_all_cmd, owner=True)
    sub.add_parser(
        "demo-data", help="Leere Datenbank mit Beispieldaten füllen (nur mit AUVO_DEMO=1)"
    ).set_defaults(global_fn=demo_cmd)
    sub.add_parser(
        "migrate", help="Datenbank von Kern und installierten Modulen auf den neuesten Stand"
    ).set_defaults(sync_fn=migrate_cmd)
    modules = sub.add_parser("modules", help="Module").add_subparsers(dest="action", required=True)
    p = modules.add_parser(
        "frontend", help="Frontend-Teile der installierten Module ins Frontend kopieren"
    )
    p.add_argument("--target", help="Zielordner (Standard: frontend/src/modules im Repository)")
    p.set_defaults(sync_fn=modules_frontend_cmd)
    p = modules.add_parser("list", help="Installierte Module und wo sie aktiv sind")
    p.set_defaults(fn=modules_list)
    for action, label in (("activate", "aktivieren"), ("deactivate", "deaktivieren")):
        p = modules.add_parser(action, help=f"Modul in einem Mandanten {label}")
        p.add_argument("module")
        p.add_argument("--tenant", required=True, help="Kurzname des Mandanten")
        p.add_argument(
            "--yes", action="store_true", help="abhängige Module ohne Rückfrage mit ändern"
        )
        p.set_defaults(fn=modules_change, active=action == "activate")
    p = modules.add_parser(
        "install", help="Modul installieren: Paket, Prüfung, Migration, Frontend-Teile"
    )
    p.add_argument("spec", help="Paket oder Pfad, z. B. ../auvo-erp-rechnungen oder git+https://…")
    p.set_defaults(sync_fn=modules_install_cmd)
    p = modules.add_parser("uninstall", help="Modul entfernen (Daten bleiben erhalten)")
    p.add_argument("module")
    p.add_argument("--yes", action="store_true", help="ohne Rückfrage")
    p.set_defaults(sync_fn=modules_uninstall_cmd)
    _add_module_commands(sub, module_commands or {})
    return parser


def _add_module_commands(sub, commands: dict) -> None:
    """Je Modul ein Unterbefehl mit seinen Befehlen (seit 0.52, `ctx.add_command`)."""
    by_module: dict[str, list] = {}
    for definition in commands.values():
        by_module.setdefault(definition.module, []).append(definition)
    for module, definitions in sorted(by_module.items()):
        group = sub.add_parser(module, help=f"Befehle des Moduls {module}").add_subparsers(
            dest="action", required=True
        )
        for definition in sorted(definitions, key=lambda d: d.name):
            p = group.add_parser(definition.name, help=definition.help)
            p.add_argument("--tenant", default="standard", help="Kurzname des Mandanten")
            if definition.configure is not None:
                definition.configure(p)
            p.set_defaults(module_cmd=definition)


def _core_commands() -> set[str]:
    parser = build_parser()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


async def _run_module_command(definition, args) -> None:
    """Befehl eines Moduls in einem Mandanten; festschreiben, außer bei `--dry-run`."""
    from .core_api import CommandError, module_active
    from .tenants.service import set_tenant_now

    settings = get_settings()
    engine = make_engine(settings.owner_database_url if definition.owner else settings.database_url)
    try:
        async with make_sessionmaker(engine)() as session:
            session.info["audit_actor"] = CLI_ACTOR
            tenant = await _tenant_by_slug(session, args.tenant)
            await set_tenant_now(session, tenant.id)
            if not await module_active(session, definition.module):
                raise CliError(f"Modul {definition.module} ist im Mandanten '{tenant.slug}' aus")
            try:
                await definition.fn(session, settings, args)
            except CommandError as exc:
                await session.rollback()
                raise CliError(str(exc)) from exc
            if getattr(args, "dry_run", False):
                await session.rollback()
            else:
                await session.commit()
    finally:
        await engine.dispose()


# ---------- Module ----------


async def _active_by_tenant(session: AsyncSession) -> dict[str, list[str]]:
    """Modul-ID → Kurznamen der Mandanten, in denen es aktiv ist."""
    from .modules.tenant import active_modules
    from .tenants.service import set_tenant_now

    result: dict[str, list[str]] = {}
    for tenant in (await session.scalars(select(Tenant).order_by(Tenant.slug))).all():
        await set_tenant_now(session, tenant.id)
        session.info.pop("auvo_active_modules", None)
        for module_id in await active_modules(session):
            result.setdefault(module_id, []).append(tenant.slug)
    await session.rollback()
    return result


async def modules_list(session: AsyncSession, _args) -> None:
    from .modules.install import loaded_modules

    active = await _active_by_tenant(session)
    mods = loaded_modules(get_settings().disabled)
    if not mods:
        print("Keine Module installiert")
    for m in mods:
        version = m.manifest.version if m.manifest else "?"
        where = ", ".join(active.get(m.key, [])) or "–"
        reason = f" ({m.reason})" if m.reason else ""
        print(f"{m.key:20} {version:10} {m.status:9} aktiv in: {where}{reason}")


async def modules_change(session: AsyncSession, args) -> None:
    from .modules.install import loaded_modules
    from .modules.tenant import ModuleChangeError, name_of, set_module_active
    from .tenants.service import set_tenant_now

    tenant = await _tenant_by_slug(session, args.tenant)
    await set_tenant_now(session, tenant.id)
    mods = loaded_modules(get_settings().disabled)
    try:
        result = await set_module_active(session, mods, args.module, args.active, confirm=args.yes)
    except ModuleChangeError as exc:
        raise CliError(str(exc)) from exc
    others = ", ".join(name_of(mods, k) for k in result.also)
    if not result.applied:
        raise CliError(f"Betrifft auch: {others}. Mit --yes gemeinsam ändern.")
    await session.commit()
    verb = "aktiviert" if args.active else "deaktiviert"
    if not result.changed:
        print(f"Unverändert: {args.module} ist bereits {verb}")
        return
    print(f"In {tenant.slug} {verb}: " + ", ".join(name_of(mods, k) for k in result.changed))


def _sync_frontend_parts() -> None:
    from .modules.frontend import DEFAULT_TARGET, sync_frontends

    try:
        sync_frontends(DEFAULT_TARGET)
        print(f"Frontend-Teile nach {DEFAULT_TARGET} kopiert (im Betrieb: npm run build)")
    except FileNotFoundError:
        print("Kein Frontend-Ordner gefunden: Frontend-Teile bitte mit dem Frontend bauen")


def modules_install_cmd(args) -> None:
    from .migrations import upgrade
    from .modules.install import InstallError, install

    try:
        new = install(args.spec, get_settings().disabled)
    except InstallError as exc:
        raise CliError(str(exc)) from exc
    names = ", ".join(f"{m.manifest.name} {m.manifest.version}" for m in new if m.manifest)
    print(f"Installiert: {names}", flush=True)
    upgrade()
    _sync_frontend_parts()
    print(
        "API neu starten (systemctl --user restart auvo-erp-api), danach unter System → Module "
        "je Mandant aktivieren. Achtung: `uv sync` entfernt per Pfad installierte Module wieder "
        "(`uv sync --inexact`)."
    )


def modules_uninstall_cmd(args) -> None:
    from .migrations import upgrade
    from .modules.install import InstallError, check_uninstall, loaded_modules, uninstall

    active = asyncio.run(_collect_active())
    mods = loaded_modules(get_settings().disabled)
    try:
        dist = check_uninstall(mods, args.module, active.get(args.module, []))
        if not args.yes:
            answer = input(f"Paket {dist} entfernen? Tabellen und Daten bleiben erhalten [j/N] ")
            if answer.strip().lower() not in ("j", "ja", "y", "yes"):
                raise CliError("Abgebrochen")
        uninstall(dist)
    except InstallError as exc:
        raise CliError(str(exc)) from exc
    upgrade(_candidates())
    _sync_frontend_parts()
    print(f"Entfernt: {dist}. API neu starten (systemctl --user restart auvo-erp-api).")


def _candidates():
    from .modules.install import importlib
    from .modules.registry import discover

    importlib.invalidate_caches()
    return discover()


async def _collect_active() -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}

    async def collect(session: AsyncSession) -> None:
        result.update(await _active_by_tenant(session))

    await _with_session(collect)
    return result


def modules_frontend_cmd(args) -> None:
    from pathlib import Path

    from .modules.frontend import DEFAULT_TARGET, sync_frontends

    target = Path(args.target) if args.target else DEFAULT_TARGET
    try:
        found = sync_frontends(target)
    except FileNotFoundError as exc:
        raise CliError(str(exc)) from exc
    names = ", ".join(sorted(found)) or "keine"
    print(f"Frontend-Teile nach {target} kopiert: {names}")


def migrate_cmd(args) -> None:
    import logging

    from .migrations import module_migration_dirs, upgrade

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    logging.getLogger("alembic").setLevel(logging.INFO)
    modules = module_migration_dirs()
    print(
        "Migriere Kern" + (" und Module: " + ", ".join(sorted(modules)) if modules else ""),
        flush=True,
    )
    upgrade()


async def _with_sessionmaker(fn, *, owner: bool = False) -> None:
    """Für Befehle, die selbst mehrere Sitzungen brauchen (Worker, Aufräumen).

    owner: als Tabelleneigentümerin verbinden (Aufräumen im Audit-Log braucht DELETE)."""
    settings = get_settings()
    engine = make_engine(settings.owner_database_url if owner else settings.database_url)
    try:
        await fn(make_sessionmaker(engine), settings)
    finally:
        await engine.dispose()


async def run_worker_cmd(sessionmaker, settings) -> None:
    import logging
    import signal

    from .mail.service import run_worker
    from .modules.jobs import run_jobs_loop

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    _activate_installed_modules(settings)  # Hintergrundaufgaben der Module (seit 0.29)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await asyncio.gather(
        run_worker(sessionmaker, settings, stop), run_jobs_loop(sessionmaker, settings, stop)
    )


async def demo_cmd(sessionmaker, settings) -> None:
    from .demo import EMAIL, PASSWORD
    from .demo.run import DemoError, fill

    try:
        new = await fill(sessionmaker, settings)
    except DemoError as exc:
        raise CliError(str(exc)) from exc
    print("Beispieldaten angelegt." if new else "Die Beispieldaten sind schon da.")
    print(f"Anmelden mit {EMAIL} und dem Passwort {PASSWORD}")


async def mail_purge_cmd(sessionmaker, settings) -> None:
    from .mail.service import purge

    count = await purge(
        sessionmaker,
        external_years=settings.mail_external_years,
        internal_months=settings.mail_internal_months,
    )
    print(
        f"{count} Mails gelöscht (extern älter als {settings.mail_external_years} Jahre, "
        f"intern älter als {settings.mail_internal_months} Monate)"
    )


async def letter_purge_cmd(sessionmaker, settings) -> None:
    from .letters.service import purge

    count = await purge(sessionmaker, years=settings.letter_years)
    print(f"{count} Briefe gelöscht (älter als {settings.letter_years} Jahre ab Jahresende)")


async def purge_all_cmd(sessionmaker, settings, *, dry_run: bool = False) -> None:
    if dry_run:
        print("Probelauf: Kern (Audit-Log, Mails, Briefe) übersprungen, Module nur gezählt")
    else:
        async with sessionmaker() as session:
            await audit_purge(session, None)
        await mail_purge_cmd(sessionmaker, settings)
        await letter_purge_cmd(sessionmaker, settings)
    await module_purge_cmd(sessionmaker, settings, dry_run=dry_run)


def _activate_installed_modules(settings, *, quiet: bool = False) -> None:
    """Module wie in der App laden und registrieren (für ihre Aufräumläufe), ohne App-Server."""
    from fastapi import FastAPI

    from . import __version__
    from .modules.base import ModuleContext
    from .modules.registry import activate, discover, load_modules

    modules = load_modules(discover(), core_version=__version__, disabled=settings.disabled)
    activate(modules, ModuleContext(app=FastAPI()))
    for m in [] if quiet else modules:
        if m.status != "active":
            print(f"Modul {m.key}: {m.status}{f' ({m.reason})' if m.reason else ''}")


async def module_purge_cmd(sessionmaker, settings, *, dry_run: bool = False) -> None:
    from .modules.purge import PURGES, run_purges

    _activate_installed_modules(settings)
    if not PURGES:
        return
    results = await run_purges(sessionmaker, settings, dry_run=dry_run)
    verb = "würden gelöscht" if dry_run else "gelöscht"
    failed = []
    for r in results:
        if r.error:
            failed.append(r)
            print(f"{r.label} ({r.tenant}): FEHLER {r.error}", file=sys.stderr)
        elif r.count or dry_run:
            print(f"{r.label} ({r.tenant}): {r.count} {verb}")
    if failed:
        raise CliError(f"{len(failed)} Aufräumläufe der Module fehlgeschlagen (siehe oben)")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    module_commands = None
    if argv and not argv[0].startswith("-") and argv[0] not in _core_commands():
        # Befehl eines Moduls: Module laden, damit ihre Befehle bekannt sind
        from .modules.commands import COMMANDS

        _activate_installed_modules(get_settings(), quiet=True)
        module_commands = COMMANDS
    args = build_parser(module_commands).parse_args(argv)
    try:
        # Aufräumen läuft als Tabelleneigentümerin: die Laufzeit-Rolle darf im Audit-Log
        # nichts löschen
        owner = getattr(args, "owner", False)
        if getattr(args, "module_cmd", None):
            asyncio.run(_run_module_command(args.module_cmd, args))
        elif getattr(args, "sync_fn", None):
            args.sync_fn(args)
        elif getattr(args, "global_fn", None):
            fn = args.global_fn
            if getattr(args, "dry_run", False):
                fn = functools.partial(fn, dry_run=True)
            asyncio.run(_with_sessionmaker(fn, owner=owner))
        else:
            asyncio.run(_with_session(lambda s: args.fn(s, args), owner=owner))
    except CliError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
