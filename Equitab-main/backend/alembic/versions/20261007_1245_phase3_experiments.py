"""phase 3: experiment and experiment_record tables

Revision ID: 9c4e1b7a2f10
Revises: 0276813f0537
Create Date: 2026-10-07 12:45:00.000000+00:00

Additive only. This migration CREATES two tables and touches nothing that
already exists: no column is dropped, renamed or retyped, and no existing row
is rewritten. Downgrade drops exactly the two tables it created, so an
experiment's records are lost on downgrade while every solver result survives.
The authoritative copy of an experiment's records is the JSONL file under
results/raw/ in any case; these tables are a queryable mirror of it.

The timestamp defaults use sa.func.now() rather than sa.text('now()'), which
renders as now() on PostgreSQL exactly as the earlier revisions do, and as
CURRENT_TIMESTAMP on SQLite. That is what allows this revision to be applied
and then reversed against a throwaway SQLite file on a machine with no
PostgreSQL, which is how it was verified. Behaviour on PostgreSQL is
unchanged.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '9c4e1b7a2f10'
down_revision: Union[str, None] = '0276813f0537'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('experiments',
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('status', sa.Enum('DRAFT', 'QUEUED', 'RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED', 'CANCELLED', name='experimentstatus', native_enum=False), nullable=False),
        sa.Column('config', sa.JSON(), nullable=False),
        sa.Column('ablation', sa.String(length=60), nullable=True),
        sa.Column('celery_task_id', sa.String(length=80), nullable=True),
        sa.Column('runner_experiment_id', sa.String(length=40), nullable=True),
        sa.Column('commit_hash', sa.String(length=64), nullable=True),
        sa.Column('working_tree_dirty', sa.Boolean(), nullable=True),
        sa.Column('environment', sa.JSON(), nullable=True),
        sa.Column('n_cells_planned', sa.Integer(), nullable=True),
        sa.Column('n_cells_done', sa.Integer(), nullable=True),
        sa.Column('progress_stage', sa.String(length=80), nullable=True),
        sa.Column('progress_percent', sa.Integer(), nullable=True),
        sa.Column('started_at', sa.String(length=40), nullable=True),
        sa.Column('finished_at', sa.String(length=40), nullable=True),
        sa.Column('wall_seconds', sa.Float(), nullable=True),
        sa.Column('raw_path', sa.Text(), nullable=True),
        sa.Column('log_path', sa.Text(), nullable=True),
        sa.Column('summary_json_path', sa.Text(), nullable=True),
        sa.Column('summary_csv_path', sa.Text(), nullable=True),
        sa.Column('summary', sa.JSON(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_experiments_celery_task_id', 'experiments', ['celery_task_id'], unique=False)
    op.create_index('ix_experiments_id', 'experiments', ['id'], unique=False)
    op.create_index('ix_experiments_name', 'experiments', ['name'], unique=False)
    op.create_index('ix_experiments_runner_experiment_id', 'experiments', ['runner_experiment_id'], unique=False)
    op.create_table('experiment_records',
        sa.Column('experiment_id', sa.String(length=36), nullable=False),
        sa.Column('record_id', sa.String(length=40), nullable=False),
        sa.Column('config_name', sa.String(length=200), nullable=True),
        sa.Column('method', sa.Enum('B1_WEIGHTED_ELASTIC', 'B2_SOLVER_DEFAULT', 'B3_MIN_CARDINALITY_MCS', 'B4_TWO_STAGE', 'PROPOSED_MCS_OWA', name='experimentmethod', native_enum=False), nullable=False),
        sa.Column('run_index', sa.Integer(), nullable=False),
        sa.Column('instance_name', sa.String(length=200), nullable=True),
        sa.Column('instance_source', sa.String(length=40), nullable=True),
        sa.Column('instance_is_benchmark', sa.Boolean(), nullable=False),
        sa.Column('instance_fingerprint', sa.String(length=80), nullable=True),
        sa.Column('generator_config', sa.JSON(), nullable=True),
        sa.Column('induction_method', sa.String(length=40), nullable=True),
        sa.Column('induction_parameter', sa.Float(), nullable=True),
        sa.Column('induction_seed', sa.Integer(), nullable=True),
        sa.Column('parse_warnings', sa.JSON(), nullable=True),
        sa.Column('n_students', sa.Integer(), nullable=True),
        sa.Column('n_courses', sa.Integer(), nullable=True),
        sa.Column('n_classes', sa.Integer(), nullable=True),
        sa.Column('n_rooms', sa.Integer(), nullable=True),
        sa.Column('n_conflict_pairs', sa.Integer(), nullable=True),
        sa.Column('diagnosis_granularity', sa.Enum('STUDENT', 'COURSE', 'TWO_LEVEL', name='granularity', native_enum=False), nullable=True),
        sa.Column('diagnosis_method', sa.String(length=40), nullable=True),
        sa.Column('lambda_value', sa.Float(), nullable=True),
        sa.Column('owa_scheme', sa.String(length=40), nullable=True),
        sa.Column('owa_weights_label', sa.String(length=80), nullable=True),
        sa.Column('attribution_constants', sa.JSON(), nullable=True),
        sa.Column('elastic_weights', sa.JSON(), nullable=True),
        sa.Column('call_time_limit_seconds', sa.Float(), nullable=True),
        sa.Column('budget_seconds', sa.Float(), nullable=True),
        sa.Column('max_candidates', sa.Integer(), nullable=True),
        sa.Column('workers', sa.Integer(), nullable=True),
        sa.Column('seed', sa.Integer(), nullable=True),
        sa.Column('solver_name', sa.String(length=60), nullable=True),
        sa.Column('solver_version', sa.String(length=40), nullable=True),
        sa.Column('commit_hash', sa.String(length=64), nullable=True),
        sa.Column('env', sa.JSON(), nullable=True),
        sa.Column('status', sa.Enum('COMPLETED', 'FEASIBLE_NO_REPAIR_NEEDED', 'INFEASIBLE_UNREPAIRED', 'TIMEOUT', 'ERROR', name='recordstatus', native_enum=False), nullable=False),
        sa.Column('feasibility_status', sa.String(length=20), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('truncated', sa.Boolean(), nullable=False),
        sa.Column('notes', sa.JSON(), nullable=True),
        sa.Column('model_variables', sa.Integer(), nullable=True),
        sa.Column('model_constraints', sa.Integer(), nullable=True),
        sa.Column('n_relaxables', sa.Integer(), nullable=True),
        sa.Column('diagnosis_status', sa.String(length=20), nullable=True),
        sa.Column('level_1_mus_size', sa.Integer(), nullable=True),
        sa.Column('level_2_mus_size', sa.Integer(), nullable=True),
        sa.Column('level_1_seconds', sa.Float(), nullable=True),
        sa.Column('level_2_seconds', sa.Float(), nullable=True),
        sa.Column('diagnosis_solver_calls', sa.Integer(), nullable=True),
        sa.Column('diagnosis_seconds', sa.Float(), nullable=True),
        sa.Column('implicated_courses', sa.JSON(), nullable=True),
        sa.Column('n_candidates', sa.Integer(), nullable=True),
        sa.Column('selected_cardinality', sa.Integer(), nullable=True),
        sa.Column('selected_keys', sa.JSON(), nullable=True),
        sa.Column('selected_families', sa.JSON(), nullable=True),
        sa.Column('repair_verified_feasible', sa.Boolean(), nullable=True),
        sa.Column('repair_verified_minimal', sa.Boolean(), nullable=True),
        sa.Column('repair_exhaustive', sa.Boolean(), nullable=True),
        sa.Column('repair_stop_reason', sa.String(length=80), nullable=True),
        sa.Column('repair_solver_calls', sa.Integer(), nullable=True),
        sa.Column('repair_seconds', sa.Float(), nullable=True),
        sa.Column('solution_status', sa.String(length=20), nullable=True),
        sa.Column('efficiency_value', sa.Float(), nullable=True),
        sa.Column('objective_value', sa.Float(), nullable=True),
        sa.Column('optimality_gap', sa.Float(), nullable=True),
        sa.Column('relaxation_magnitudes', sa.JSON(), nullable=True),
        sa.Column('total_incidence', sa.Float(), nullable=True),
        sa.Column('worst_incidence', sa.Float(), nullable=True),
        sa.Column('mean_incidence', sa.Float(), nullable=True),
        sa.Column('affected_students', sa.Integer(), nullable=True),
        sa.Column('gini', sa.Float(), nullable=True),
        sa.Column('owa_value', sa.Float(), nullable=True),
        sa.Column('combined_value', sa.Float(), nullable=True),
        sa.Column('tail_levels', sa.JSON(), nullable=True),
        sa.Column('poer_value', sa.Float(), nullable=True),
        sa.Column('poer_status', sa.String(length=40), nullable=True),
        sa.Column('started_at', sa.String(length=40), nullable=True),
        sa.Column('finished_at', sa.String(length=40), nullable=True),
        sa.Column('wall_seconds', sa.Float(), nullable=True),
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['experiment_id'], ['experiments.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('experiment_id', 'record_id', name='uq_experiment_record'),
    )
    op.create_index('ix_experiment_records_experiment_id', 'experiment_records', ['experiment_id'], unique=False)
    op.create_index('ix_experiment_records_id', 'experiment_records', ['id'], unique=False)
    op.create_index('ix_experiment_records_instance_fingerprint', 'experiment_records', ['instance_fingerprint'], unique=False)
    op.create_index('ix_experiment_records_method', 'experiment_records', ['method'], unique=False)
    op.create_index('ix_experiment_records_method_status', 'experiment_records', ['method', 'status'], unique=False)
    op.create_index('ix_experiment_records_record_id', 'experiment_records', ['record_id'], unique=False)
    op.create_index('ix_experiment_records_scale', 'experiment_records', ['n_students', 'diagnosis_granularity'], unique=False)
    op.create_index('ix_experiment_records_status', 'experiment_records', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_experiment_records_status', table_name='experiment_records')
    op.drop_index('ix_experiment_records_scale', table_name='experiment_records')
    op.drop_index('ix_experiment_records_record_id', table_name='experiment_records')
    op.drop_index('ix_experiment_records_method_status', table_name='experiment_records')
    op.drop_index('ix_experiment_records_method', table_name='experiment_records')
    op.drop_index('ix_experiment_records_instance_fingerprint', table_name='experiment_records')
    op.drop_index('ix_experiment_records_id', table_name='experiment_records')
    op.drop_index('ix_experiment_records_experiment_id', table_name='experiment_records')
    op.drop_table('experiment_records')
    op.drop_index('ix_experiments_runner_experiment_id', table_name='experiments')
    op.drop_index('ix_experiments_name', table_name='experiments')
    op.drop_index('ix_experiments_id', table_name='experiments')
    op.drop_index('ix_experiments_celery_task_id', table_name='experiments')
    op.drop_table('experiments')
