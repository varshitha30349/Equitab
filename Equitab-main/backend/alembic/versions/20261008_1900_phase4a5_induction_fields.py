"""phase4a.5 induction and diagnosis-strategy provenance

Adds the five columns the Phase 4A.5 protocol amendment requires on every
induced experiment record: the induction's beta, the feasibility status before
and after the induction, the raw solver core size, and whether a two-level
diagnosis actually reached its level 2.

All nullable: pilot rows predate the amendment and must not be rewritten, so a
null means "not recorded under this amendment", never a measured zero.

Revision ID: 5b2e7c4a1f06
Revises: 4a1c9d2b7e83
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '5b2e7c4a1f06'
down_revision: Union[str, None] = '4a1c9d2b7e83'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "experiment_records"

COLUMNS = (
    ("induction_beta", sa.Float()),
    ("pre_induction_status", sa.String(20)),
    ("post_induction_status", sa.String(20)),
    ("core_size", sa.Integer()),
    ("diagnosis_level2_reached", sa.Boolean()),
)


def upgrade() -> None:
    for name, type_ in COLUMNS:
        op.add_column(TABLE, sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    for name, _type in reversed(COLUMNS):
        op.drop_column(TABLE, name)
