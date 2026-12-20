"""API tokens for /api/platform/*: make, list, revoke. See services/platform_tokens.py.

    python -m app.commands.platform_tokens create "hosting service" --as admin@example.org
    python -m app.commands.platform_tokens list
    python -m app.commands.platform_tokens revoke "hosting service"

In a container: docker compose exec backend python -m app.commands.platform_tokens ...
"""

import warnings

import click
from sqlalchemy.exc import SAWarning

# Notes on the models, printed over the one line that matters here.
warnings.filterwarnings("ignore", category=SAWarning)

from app.models import PlatformApiToken, User
from app.services import platform_tokens
from app.services.rbac_service import is_platform_admin
from app.tasks.rls_helpers import admin_db_session


@click.group()
def cli():
    """API tokens for the platform-administration routes."""


@cli.command()
@click.argument("name")
@click.option("--as", "email", required=True, help="The platform administrator it acts as.")
def create(name: str, email: str):
    """Make a token and print it, once."""
    with admin_db_session() as db:
        user = db.query(User).filter_by(email=email.strip().lower()).first()
        if user is None or user.status != "active":
            raise click.ClickException(f"There is no active user {email}.")
        if not is_platform_admin(user.user_id, session=db):
            raise click.ClickException(f"{email} is not a platform administrator.")
        if db.query(PlatformApiToken).filter_by(name=name, revoked_at=None).first():
            raise click.ClickException(f"There is already a token named {name!r}. Revoke it first.")
        token = platform_tokens.create(db, name=name, user=user)
        db.commit()
    click.echo(token)
    click.echo("Keep this somewhere safe: it is not shown again.", err=True)


@cli.command("list")
def list_tokens():
    """Every token, with who it acts as and when it was last used."""
    with admin_db_session() as db:
        rows = (
            db.query(PlatformApiToken, User.email)
            .join(User, User.user_id == PlatformApiToken.user_id)
            .order_by(PlatformApiToken.created_at)
            .all()
        )
        for token, email in rows:
            state = f"revoked {token.revoked_at:%Y-%m-%d}" if token.revoked_at else "live"
            used = f"last used {token.last_used_at:%Y-%m-%d}" if token.last_used_at else "never used"
            click.echo(f"{token.name}\t{email}\t{state}\t{used}")


@cli.command()
@click.argument("name")
def revoke(name: str):
    """Stop a token working, at once."""
    with admin_db_session() as db:
        if not platform_tokens.revoke(db, name):
            raise click.ClickException(f"There is no live token named {name!r}.")
        db.commit()
    click.echo(f"Revoked {name!r}.")


if __name__ == "__main__":
    cli()
