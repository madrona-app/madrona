"""Library: the circulation permissions' names say what they cover now

They were named when circulation was reading-room requests only; lending,
holds, fines, notices and the rest have since come under them. The seed
adds permissions but leaves existing rows, so existing databases get the
new names here.

Revision ID: fea4a326d63f
Revises: 4835b594cf6e
Create Date: 2026-12-24 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "fea4a326d63f"
down_revision: Union[str, None] = "4835b594cf6e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (key, new name, new description, old name, old description)
_NAMES = (
    ("library.circulation.view", "View Library Circulation",
     "See loans, holds, reading-room requests and visits, fines, notices, the circulation rules and the calendar",
     "View Library Requests", "See reading-room requests: which patron asked for which copy"),
    ("library.circulation.edit", "Handle Library Circulation",
     "Lend, renew, check in and declare copies lost; place holds and reading-room requests; sign patrons in; take payments",
     "Handle Library Requests", "Place reading-room requests, fetch, hand out and take back copies, and close requests"),
    ("library.circulation.manage", "Manage Library Circulation",
     "Set loan and fine policies, circulation rules and the calendar; waive and refund charges; send notices; self-check accounts",
     "Manage Library Circulation Rules", "Set the library's loan policies and the circulation rules that choose them"),
)


def _rename(new: bool) -> None:
    for key, name, description, old_name, old_description in _NAMES:
        op.get_bind().execute(
            sa.text("UPDATE permissions SET display_name = :n, description = :d WHERE permission_key = :k"),
            {"k": key, "n": name if new else old_name, "d": description if new else old_description},
        )


def upgrade() -> None:
    _rename(True)


def downgrade() -> None:
    _rename(False)
