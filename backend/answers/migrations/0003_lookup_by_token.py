# A candidate opens their link with no active company: find which company the
# request belongs to by the hash of its token, across companies. SECURITY DEFINER
# runs it as the migration role; it returns two ids for one exact hash, nothing else.

from django.db import migrations

LOOKUP = """
CREATE OR REPLACE FUNCTION app_answer_request_by_token(p_token_hash text)
RETURNS TABLE (id bigint, company_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT r.id, r.company_id
    FROM public.answers_answerrequest r
    WHERE r.token_hash = p_token_hash
$$;

REVOKE ALL ON FUNCTION app_answer_request_by_token(text) FROM PUBLIC;
"""


class Migration(migrations.Migration):
    dependencies = [("answers", "0002_initial")]

    operations = [
        migrations.RunSQL(
            LOOKUP,
            reverse_sql="DROP FUNCTION IF EXISTS app_answer_request_by_token(text);",
        ),
    ]
