from alembic import op

revision = "20261222_0012"
down_revision = "20261222_0011"
branch_labels = None
depends_on = None

# Facts provenance and the file name proposal belong to the bytes like the facts
# themselves; step_runs keeps only a log. The capture time becomes a column so
# step 6 no longer reads a format-specific key from the technical data.
SCHEMA = r"""
ALTER TABLE contents
    ADD COLUMN captured_at timestamp,
    ADD COLUMN proposed_filename text CHECK (
        length(btrim(proposed_filename)) BETWEEN 1 AND 255
        AND proposed_filename !~ '[/\\[:cntrl:]]'
        AND proposed_filename NOT IN ('.', '..')
    ),
    ADD COLUMN facts_model text CHECK (length(facts_model) > 0),
    ADD COLUMN facts_prompt_version integer CHECK (facts_prompt_version > 0),
    ADD CONSTRAINT contents_facts_provenance CHECK (
        (proposed_filename IS NULL) = (facts_model IS NULL)
        AND (facts_model IS NULL) = (facts_prompt_version IS NULL)
    );

DO $$
DECLARE
    item record;
BEGIN
    FOR item IN
        SELECT id, technical ->> 'captured_at_exif' AS captured FROM contents
        WHERE technical ->> 'captured_at_exif' ~ '^\d{4}:\d{2}:\d{2} \d{2}:\d{2}:\d{2}'
    LOOP
        BEGIN
            -- to_timestamp accepts placeholders such as 0000:00:00 and yields
            -- dates Python cannot read; keep only values that round-trip.
            UPDATE contents
            SET captured_at = parsed.value
            FROM (
                SELECT to_timestamp(left(item.captured, 19), 'YYYY:MM:DD HH24:MI:SS')::timestamp AS value
            ) AS parsed
            WHERE id = item.id
                AND to_char(parsed.value, 'YYYY:MM:DD HH24:MI:SS') = left(item.captured, 19)
                AND parsed.value >= timestamp '1800-01-01';
        EXCEPTION WHEN others THEN
            NULL;
        END;
    END LOOP;
END $$;

UPDATE contents AS c
SET proposed_filename = latest.filename, facts_model = latest.model,
    facts_prompt_version = latest.prompt_version
FROM (
    SELECT DISTINCT ON (u.content_id)
        u.content_id, r.result -> 'facts' ->> 'filename' AS filename,
        r.result ->> 'model' AS model, (r.result ->> 'prompt_version')::integer AS prompt_version
    FROM step_runs AS r JOIN uploads AS u ON u.id = r.upload_id
    WHERE r.step = 'extract_facts' AND r.status = 'succeeded'
        AND r.result -> 'facts' ->> 'filename' IS NOT NULL
        AND r.result ->> 'model' IS NOT NULL
        AND r.result ->> 'prompt_version' ~ '^[1-9][0-9]*$'
        AND u.content_id IS NOT NULL
    ORDER BY u.content_id, r.finished_at DESC
) AS latest
WHERE c.id = latest.content_id;

-- Reused runs never recorded model and prompt; they reused the content's facts.
UPDATE step_runs AS r
SET result = r.result || jsonb_build_object(
    'model', c.facts_model, 'prompt_version', c.facts_prompt_version
)
FROM uploads AS u JOIN contents AS c ON c.id = u.content_id
WHERE r.upload_id = u.id AND r.step = 'extract_facts' AND r.status = 'succeeded'
    AND NOT r.result ? 'model' AND c.facts_model IS NOT NULL;

UPDATE step_runs SET result = nullif(result - 'facts', '{}'::jsonb)
WHERE step = 'extract_facts' AND result ? 'facts';
"""

DOWNGRADE = r"""
UPDATE step_runs AS r
SET result = coalesce(r.result, '{}'::jsonb)
    || jsonb_build_object('facts', jsonb_build_object('filename', c.proposed_filename))
FROM uploads AS u JOIN contents AS c ON c.id = u.content_id
WHERE r.upload_id = u.id AND r.step = 'extract_facts' AND r.status = 'succeeded'
    AND c.proposed_filename IS NOT NULL;

ALTER TABLE contents
    DROP CONSTRAINT contents_facts_provenance,
    DROP COLUMN facts_prompt_version,
    DROP COLUMN facts_model,
    DROP COLUMN proposed_filename,
    DROP COLUMN captured_at;
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    op.execute(DOWNGRADE)
