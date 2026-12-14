"""Create the standalone R1 writing workspace."""
from alembic import op

revision = "0001_workspace"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    statements = (
        """CREATE TABLE projects (
          id TEXT PRIMARY KEY, created TEXT NOT NULL, current_revision INTEGER NOT NULL DEFAULT 1,
          legacy_key TEXT UNIQUE
        )""",
        """CREATE TABLE project_versions (
          project_id TEXT REFERENCES projects(id), revision INTEGER NOT NULL,
          title TEXT NOT NULL, brief TEXT NOT NULL, created TEXT NOT NULL,
          PRIMARY KEY (project_id, revision)
        )""",
        """CREATE TABLE chapters (
          id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
          title TEXT NOT NULL, position INTEGER NOT NULL, head_id TEXT,
          UNIQUE (project_id, position), FOREIGN KEY (id, head_id) REFERENCES versions(chapter_id, id)
        )""",
        """CREATE TABLE versions (
          id TEXT PRIMARY KEY, chapter_id TEXT NOT NULL REFERENCES chapters(id), parent_id TEXT,
          restored_from TEXT, document TEXT NOT NULL, body TEXT NOT NULL,
          source TEXT NOT NULL CHECK (source IN ('manual','proposal','restore','legacy')),
          created TEXT NOT NULL, UNIQUE (chapter_id, id),
          FOREIGN KEY (chapter_id, parent_id) REFERENCES versions(chapter_id, id),
          FOREIGN KEY (chapter_id, restored_from) REFERENCES versions(chapter_id, id)
        )""",
        """CREATE TABLE tasks (
          id TEXT PRIMARY KEY, chapter_id TEXT NOT NULL REFERENCES chapters(id),
          base_id TEXT NOT NULL, request_key TEXT NOT NULL UNIQUE, snapshot TEXT NOT NULL,
          state TEXT NOT NULL CHECK (state IN
            ('plan','queued','running','pausing','paused','review','done','failed','cancelled')),
          attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 3,
          error TEXT, created TEXT NOT NULL, updated TEXT NOT NULL,
          FOREIGN KEY (chapter_id, base_id) REFERENCES versions(chapter_id, id)
        )""",
        "CREATE INDEX task_queue ON tasks(state, created, id)",
        """CREATE TABLE proposals (
          task_id TEXT PRIMARY KEY REFERENCES tasks(id), paragraph INTEGER NOT NULL,
          original TEXT NOT NULL, replacement TEXT NOT NULL, reason TEXT NOT NULL, model_result TEXT NOT NULL,
          state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','accepted','rejected')),
          result_id TEXT REFERENCES versions(id)
        )""",
        """CREATE TABLE task_events (
          id INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
          kind TEXT NOT NULL, message TEXT NOT NULL, created TEXT NOT NULL
        )""",
        "CREATE INDEX task_event_cursor ON task_events(task_id, id)",
        """CREATE TABLE model_profiles (
          id INTEGER PRIMARY KEY CHECK (id = 1), config TEXT NOT NULL
        )""",
        """CREATE TABLE model_probes (
          id INTEGER PRIMARY KEY, config TEXT NOT NULL, result TEXT NOT NULL, created TEXT NOT NULL
        )""",
    )
    for statement in statements:
        op.execute(statement)


def downgrade():
    raise RuntimeError("R1 data is preserved. Roll back by using the legacy app or an independent backup.")
