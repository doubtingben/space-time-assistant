"""Initial Space-Time Assistant schema with PostGIS spatial indexes.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    if is_pg:
        op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "places",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("address", sa.String(500), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("radius_meters", sa.Float(), nullable=False, server_default="100.0"),
        sa.Column("wifi_ssids", sa.JSON(), nullable=False),
        sa.Column("category", sa.String(100), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_places_name", "places", ["name"])

    op.create_table(
        "commitments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("time_mode", sa.String(20), nullable=False, server_default="fixed"),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "place_id",
            sa.String(36),
            sa.ForeignKey("places.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("raw_location", sa.String(500), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("is_virtual", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("flexibility", sa.String(20), nullable=False, server_default="rigid"),
        sa.Column("prep_buffer_minutes", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("travel_mode", sa.String(20), nullable=False, server_default="driving"),
        sa.Column("source_type", sa.String(40), nullable=False, server_default="agent_chat"),
        sa.Column("source_id", sa.String(255), nullable=True),
        sa.Column("external_etag", sa.String(255), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_commitments_time_mode", "commitments", ["time_mode"])
    op.create_index("ix_commitments_start_at", "commitments", ["start_at"])
    op.create_index("ix_commitments_due_at", "commitments", ["due_at"])
    op.create_index("ix_commitments_place_id", "commitments", ["place_id"])
    op.create_index("ix_commitments_source_type", "commitments", ["source_type"])
    op.create_index("ix_commitments_source_id", "commitments", ["source_id"])
    op.create_index("ix_commitments_status", "commitments", ["status"])
    op.create_index("ix_commitments_source_lookup", "commitments", ["source_type", "source_id"])

    op.create_table(
        "location_samples",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("device_id", sa.String(120), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("accuracy_meters", sa.Float(), nullable=False, server_default="50.0"),
        sa.Column("altitude_meters", sa.Float(), nullable=True),
        sa.Column("speed_mps", sa.Float(), nullable=True),
        sa.Column("heading_deg", sa.Float(), nullable=True),
        sa.Column("motion_state", sa.String(30), nullable=False, server_default="unknown"),
        sa.Column("wifi_ssid", sa.String(128), nullable=True),
        sa.Column("battery_level", sa.Float(), nullable=True),
        sa.Column("event_type", sa.String(40), nullable=True),
        sa.Column("place_hint_id", sa.String(36), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_location_samples_source", "location_samples", ["source"])
    op.create_index("ix_location_samples_device_id", "location_samples", ["device_id"])
    op.create_index("ix_location_samples_recorded_at", "location_samples", ["recorded_at"])

    op.create_table(
        "user_location_state",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("accuracy_meters", sa.Float(), nullable=False, server_default="50.0"),
        sa.Column("motion_state", sa.String(30), nullable=False, server_default="unknown"),
        sa.Column("speed_mps", sa.Float(), nullable=True),
        sa.Column("heading_deg", sa.Float(), nullable=True),
        sa.Column(
            "current_place_id",
            sa.String(36),
            sa.ForeignKey("places.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("current_place_entered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("primary_source", sa.String(50), nullable=False, server_default="unknown"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "alert_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("alert_type", sa.String(40), nullable=False),
        sa.Column(
            "commitment_id",
            sa.String(36),
            sa.ForeignKey("commitments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "place_id",
            sa.String(36),
            sa.ForeignKey("places.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("urgency", sa.String(20), nullable=False, server_default="active"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("dedupe_key", sa.String(255), nullable=False, unique=True),
        sa.Column("delivered", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_alert_records_alert_type", "alert_records", ["alert_type"])
    op.create_index("ix_alert_records_dedupe_key", "alert_records", ["dedupe_key"], unique=True)
    op.create_index("ix_alert_records_delivered", "alert_records", ["delivered"])
    op.create_index("ix_alert_records_created_at", "alert_records", ["created_at"])

    op.create_table(
        "device_registrations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("device_id", sa.String(120), nullable=False, unique=True),
        sa.Column("platform", sa.String(20), nullable=False),
        sa.Column("push_token", sa.String(512), nullable=False),
        sa.Column("bundle_id", sa.String(200), nullable=True),
        sa.Column("is_sandbox", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "integration_credentials",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("provider", sa.String(40), nullable=False, unique=True),
        sa.Column("access_token", sa.Text(), nullable=False),
        sa.Column("refresh_token", sa.Text(), nullable=True),
        sa.Column("token_type", sa.String(40), nullable=False, server_default="Bearer"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scope", sa.Text(), nullable=True),
        sa.Column("sync_cursor", sa.Text(), nullable=True),
        sa.Column("extra_json", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tool_calls_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_messages_session_id", "chat_messages", ["session_id"])
    op.create_index("ix_chat_messages_created_at", "chat_messages", ["created_at"])

    op.create_table(
        "user_preferences",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value_json", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    if is_pg:
        # Spatial functional GiST indexes using PostGIS geography points
        op.execute(
            "CREATE INDEX ix_places_geog ON places USING GIST "
            "((ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography))"
        )
        op.execute(
            "CREATE INDEX ix_location_samples_geog ON location_samples USING GIST "
            "((ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography))"
        )


def downgrade() -> None:
    op.drop_table("user_preferences")
    op.drop_table("chat_messages")
    op.drop_table("integration_credentials")
    op.drop_table("device_registrations")
    op.drop_table("alert_records")
    op.drop_table("user_location_state")
    op.drop_table("location_samples")
    op.drop_table("commitments")
    op.drop_table("places")
