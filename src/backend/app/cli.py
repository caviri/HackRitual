"""
HackRitual CLI — operational commands for managing a deployment.

Usage (after install)::

    hackritual --help
    hackritual serve
    hackritual migrate
    hackritual health

Usage with uv (without install)::

    uv run hackritual --help
"""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(
    name="hackritual",
    help="HackRitual — an easy-to-summon platform for ritualised collaborative invention.",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)

console = Console()
err_console = Console(stderr=True, style="red")


# --------------------------------------------------------------------------- #
# serve
# --------------------------------------------------------------------------- #
@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", help="Bind host."),
    port: int = typer.Option(7860, help="Bind port (HF Spaces default: 7860)."),
    reload: bool = typer.Option(False, "--reload", help="Enable hot-reload (dev only)."),
    workers: int = typer.Option(1, help="Number of uvicorn worker processes."),
) -> None:
    """
    Start the HackRitual API server with uvicorn.

    In production this is called by ``docker/entrypoint.sh``.
    In development use ``--reload`` for automatic code reloading.

    Examples::

        hackritual serve --reload
        hackritual serve --port 8080
    """
    import uvicorn

    console.print(f"[bold green]Starting HackRitual[/] on {host}:{port}")
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=reload,
        workers=workers if not reload else 1,
        log_config=None,  # we configure logging ourselves
    )


# --------------------------------------------------------------------------- #
# migrate
# --------------------------------------------------------------------------- #
@app.command()
def migrate(
    revision: str = typer.Argument("head", help="Alembic revision target (default: head)."),
) -> None:
    """
    Run Alembic database migrations.

    Applies all pending migrations up to ``revision`` (default: ``head``).
    Safe to run on every startup — already-applied migrations are skipped.

    Examples::

        hackritual migrate
        hackritual migrate head
        hackritual migrate <revision_id>
    """
    import os

    from alembic.config import Config

    from alembic import command

    alembic_cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    console.print(f"[bold]Running migrations[/] → [cyan]{revision}[/]")
    try:
        command.upgrade(alembic_cfg, revision)
        console.print("[bold green]Migrations complete.[/]")
    except Exception as exc:
        err_console.print(f"Migration failed: {exc}")
        raise typer.Exit(code=1)


@app.command()
def preset(
    path: Path,
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview the import without saving."),
) -> None:
    """Apply a JSON event preset to a migrated DRAFT database."""
    import sqlite3

    from pydantic import ValidationError
    from sqlalchemy import create_engine
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool

    from app.config import settings
    from app.database import SessionLocal
    from app.schemas.presets import EventPreset
    from app.services.presets import PresetError, apply_preset

    try:
        with path.open("rb") as source:
            raw = source.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise PresetError("Preset exceeds 1 MiB.")
        data = EventPreset.model_validate_json(raw)
        target = Path(settings.db_path)
        if not target.is_file() or target.stat().st_size == 0:
            if dry_run:
                console.print("Dry run. Valid preset. Run migrate to initialize the database.")
                return
            raise PresetError("Run migrate before applying a preset.")
        if dry_run:
            # The server's normal connection updates SQLite's journal mode.
            uri = target.resolve().as_uri() + "?mode=ro"
            reader = create_engine(
                "sqlite://", creator=lambda: sqlite3.connect(uri, uri=True), poolclass=NullPool
            )
            with Session(reader) as db:
                report = apply_preset(db, data, dry_run=True)
        else:
            with SessionLocal() as db:
                report = apply_preset(db, data, dry_run=False)
                db.commit()
    except ValidationError as exc:
        for issue in exc.errors(include_input=False):
            field = ".".join(map(str, issue["loc"])) or "document"
            err_console.print(f"Invalid preset field {field} — {issue['msg']}", markup=False)
        raise typer.Exit(1) from None
    except (PresetError, OSError) as exc:
        err_console.print(str(exc), markup=False)
        raise typer.Exit(1) from None
    except SQLAlchemyError:
        err_console.print("Preset failed. Check the database path and pending migrations.")
        raise typer.Exit(1) from None
    console.print("Dry run. No changes saved." if dry_run else "Preset applied.")
    console.print("Changes — " + (", ".join(report.changed) or "none"), markup=False)
    if report.preserved:
        console.print("Keeper edits preserved — " + ", ".join(report.preserved), markup=False)


# --------------------------------------------------------------------------- #
# restore
# --------------------------------------------------------------------------- #
@app.command()
def restore(archive: Path, target: Path) -> None:
    """Verify a private snapshot and restore it into a new or empty directory."""
    from app.services.recovery import BackupError, restore_backup

    try:
        event_id = restore_backup(archive, target)
    except (BackupError, OSError) as exc:
        err_console.print(f"Restore failed: {exc}", markup=False)
        raise typer.Exit(code=1)
    console.print(f"Verified and restored {event_id} into {target}.", markup=False)


# --------------------------------------------------------------------------- #
# health
# --------------------------------------------------------------------------- #
@app.command()
def health(
    url: str = typer.Option(
        "http://localhost:7860",
        help="Base URL of the running HackRitual instance.",
    ),
) -> None:
    """
    Check the health of a running HackRitual instance.

    Calls ``GET /api/health`` and pretty-prints the response.
    Exits with code 1 if the check fails or the server is unreachable.

    Examples::

        hackritual health
        hackritual health --url https://my-space.hf.space
    """
    import json as _json
    import urllib.request

    endpoint = f"{url.rstrip('/')}/api/health"
    console.print(f"Checking [cyan]{endpoint}[/] ...")

    try:
        with urllib.request.urlopen(endpoint, timeout=10) as resp:
            data: dict = _json.loads(resp.read())
    except Exception as exc:
        err_console.print(f"Health check failed: {exc}")
        raise typer.Exit(code=1)

    table = Table(title="HackRitual Health", show_header=True)
    table.add_column("Field", style="bold")
    table.add_column("Value")

    status_style = "green" if data.get("db_ok") else "red"
    storage_style = "green" if data.get("persistent_storage") else "yellow"

    table.add_row("status", f"[green]{data.get('status', '?')}[/]")
    table.add_row("version", str(data.get("version", "?")))
    table.add_row("event_id", str(data.get("event_id", "?")))
    table.add_row("event_state", str(data.get("event_state", "?")))
    table.add_row("db_ok", f"[{status_style}]{data.get('db_ok', '?')}[/]")
    table.add_row(
        "persistent_storage",
        f"[{storage_style}]{data.get('persistent_storage', '?')}[/]",
    )

    console.print(table)

    if not data.get("db_ok"):
        err_console.print("ERROR: database is not healthy.")
        raise typer.Exit(code=1)

    if not data.get("persistent_storage"):
        console.print(
            "[yellow]WARNING:[/] Storage is ephemeral — data will be lost on restart."
        )


# --------------------------------------------------------------------------- #
# simulate
# --------------------------------------------------------------------------- #
@app.command()
def simulate(
    fresh: bool = typer.Option(
        True,
        "--fresh/--keep",
        help="Reset the event to DRAFT before running (default), or keep its current state.",
    ),
) -> None:
    """
    Run the Rite of Many Hands — a full lifecycle simulation.

    Summons a cast of human and machine agents and drives the event through
    every state (DRAFT → OPEN → FROZEN → FINAL → ARCHIVED) over the real API:
    the gathered register, teams form, the gates close, a verdict is sealed,
    and the chronicle is read back.

    A test tool and a living demo. With ``--fresh`` (default) the event is
    reset to DRAFT first; ``--keep`` runs against the current state.

    Examples::

        hackritual simulate
        hackritual simulate --keep
    """
    import asyncio

    from app.services.ritual_sim import run_ritual

    _STYLE = {
        "phase": "bold magenta",
        "act": "white",
        "ward": "bold yellow",
        "ok": "green",
        "warn": "yellow",
        "chronicle": "cyan",
    }

    def narrate(kind: str, message: str) -> None:
        console.print(message, style=_STYLE.get(kind, "white"))

    console.print("[bold magenta]◆ The Rite of Many Hands[/]\n")
    try:
        report = asyncio.run(run_ritual(narrator=narrate, fresh=fresh))
    except Exception as exc:
        err_console.print(f"The ritual collapsed: {exc}")
        raise typer.Exit(code=1)

    table = Table(title="The ritual is complete", show_header=True)
    table.add_column("Measure", style="bold")
    table.add_column("Value")
    table.add_row("final state", f"[green]{report.final_state}[/]")
    table.add_row("states visited", " → ".join(report.states_visited))
    table.add_row("participants", str(report.participants_created))
    table.add_row("teams formed", str(report.teams_created))
    table.add_row("members joined", str(report.members_joined))
    table.add_row("projects proposed", str(report.projects_proposed))
    table.add_row("submissions", str(report.submissions_created))
    table.add_row("agent submissions", str(report.agent_submissions))
    table.add_row("files attached", str(report.files_attached))
    table.add_row("leaderboard entries", str(report.leaderboard_entries))
    table.add_row("scores overridden", str(report.scores_overridden))
    table.add_row("top score", str(report.top_score))
    table.add_row("artefact files", str(report.export_files))
    table.add_row("wards held", str(report.wards_held))
    table.add_row("audit entries", str(report.audit_entries))
    console.print()
    console.print(table)


# --------------------------------------------------------------------------- #
# info
# --------------------------------------------------------------------------- #
@app.command()
def info() -> None:
    """
    Print current configuration summary (non-secret fields only).

    Reads settings from the environment / .env file and displays them in
    a table.  Secret values (JWT_SECRET, GITHUB_TOKEN) are
    masked to avoid accidental exposure.
    """
    try:
        from app.config import settings
    except Exception as exc:
        err_console.print(f"Failed to load settings: {exc}")
        raise typer.Exit(code=1)

    table = Table(title="HackRitual Configuration", show_header=True)
    table.add_column("Setting", style="bold")
    table.add_column("Value")

    _SECRET = "[dim]*** hidden ***[/]"

    rows: list[tuple[str, str]] = [
        ("app_base_url", settings.app_base_url),
        ("app_version", settings.app_version),
        ("log_level", settings.log_level),
        ("db_path", settings.db_path),
        ("upload_dir", settings.upload_dir),
        ("jwt_secret", _SECRET),
        ("access_key_secret", _SECRET if settings.access_key_secret else "local key file"),
        ("jwt_algorithm", settings.jwt_algorithm),
        ("jwt_expire_minutes", str(settings.jwt_expire_minutes)),
        ("event_id", settings.event_id),
        ("event_title", settings.event_title),
        ("event_type", settings.event_type),
        ("event_start", str(settings.event_start)),
        ("event_end", str(settings.event_end)),
        ("admin_seed_emails", settings.admin_seed_emails),
        ("admin_password", _SECRET),
        ("github_export_repo", settings.github_export_repo or "[dim]not set[/]"),
        ("github_token", _SECRET if settings.github_token else "[dim]not set[/]"),
    ]
    for key, val in rows:
        table.add_row(key, val)

    console.print(table)


# --------------------------------------------------------------------------- #
# Entry point for `python -m app.cli` (in addition to the installed `hackritual`)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    app()
