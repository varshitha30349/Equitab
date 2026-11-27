"""phase4a frozen protocol fields on experiment_records

Adds the benchmark-provenance, modelled-scope, frozen-configuration,
diagnosis-verification, enumeration, equity-detail and scalability columns that
the Phase 4A experimental protocol requires every record to carry.

Every column is nullable: historical rows predate the protocol and must not be
rewritten, so a null here means "not recorded under this protocol" rather than
a measured zero.

Revision ID: 4a1c9d2b7e83
Revises: 9c4e1b7a2f10
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '4a1c9d2b7e83'
down_revision: Union[str, None] = '9c4e1b7a2f10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "experiment_records"

COLUMNS = (
    ("benchmark", sa.String(40)),
    ("benchmark_population", sa.String(40)),
    ("instance_file", sa.String(120)),
    ("n_distributions", sa.Integer()),
    ("modeled_subset", sa.Text()),
    ("unsupported_features", sa.JSON()),
    ("equity_applicable", sa.Boolean()),
    ("ablation", sa.String(40)),
    ("overlap_encoding", sa.String(20)),
    ("solve_time_limit_seconds", sa.Float()),
    ("construction_time_limit_seconds", sa.Float()),
    ("diagnosis_budget_seconds", sa.Float()),
    ("duplicate_patience", sa.Integer()),
    ("repeats", sa.Integer()),
    ("pythonhashseed", sa.String(20)),
    ("memory_limit_mb", sa.Integer()),
    ("mus_verified_infeasible", sa.Boolean()),
    ("mus_verified_subset_minimal", sa.Boolean()),
    ("candidate_cardinalities", sa.JSON()),
    ("selection_basis", sa.String(48)),
    ("theta_1", sa.Float()),
    ("incidence_vector_sha256", sa.String(64)),
    ("incidence_vector", sa.JSON()),
    ("overlap_constraints", sa.Integer()),
    ("arith_pair_aux_vars", sa.Integer()),
    ("hybrid_pairwise_pairs", sa.Integer()),
    ("hybrid_arithmetic_pairs", sa.Integer()),
    ("hybrid_skipped_pairs", sa.Integer()),
    ("build_seconds", sa.Float()),
    ("peak_rss_mb", sa.Float()),
    ("solve_seconds", sa.Float()),
    ("timed_out", sa.Boolean()),
)


def upgrade() -> None:
    for name, type_ in COLUMNS:
        op.add_column(TABLE, sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    for name, _type in reversed(COLUMNS):
        op.drop_column(TABLE, name)
