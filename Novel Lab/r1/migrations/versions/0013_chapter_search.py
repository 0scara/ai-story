"""Index current manuscript text with SQLite trigram search."""
from alembic import op

revision = "0013_chapter_search"
down_revision = "0012_segment_repair"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE VIRTUAL TABLE chapter_search USING fts5(chapter_id UNINDEXED,body,tokenize='trigram')""")
    op.execute("""INSERT INTO chapter_search(chapter_id,body)
        SELECT c.id,v.body FROM chapters c JOIN versions v ON v.id=c.head_id""")
    op.execute("""CREATE TRIGGER chapter_search_update AFTER UPDATE OF head_id ON chapters BEGIN
        DELETE FROM chapter_search WHERE chapter_id=NEW.id;
        INSERT INTO chapter_search(chapter_id,body) SELECT NEW.id,v.body FROM versions v WHERE v.id=NEW.head_id;
    END""")
    op.execute("""CREATE TRIGGER chapter_search_delete AFTER DELETE ON chapters BEGIN
        DELETE FROM chapter_search WHERE chapter_id=OLD.id;
    END""")


def downgrade():
    op.execute("DROP TRIGGER chapter_search_delete")
    op.execute("DROP TRIGGER chapter_search_update")
    op.execute("DROP TABLE chapter_search")
