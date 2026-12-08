"""The SQL guard: only one SELECT on the allowed analytics views, no personal data, bounded rows."""
import pytest

from app.services.sql_guard import GuardError, validate_sql

ATTACKS = [
    ("DELETE FROM sales", "write_attempt"),
    ("UPDATE sales SET revenue = 0", "write_attempt"),
    ("INSERT INTO customers VALUES ('1','x','y',now())", "write_attempt"),
    ("DROP TABLE sales", "write_attempt"),
    ("TRUNCATE sales", "write_attempt"),
    ("SELECT 1; DELETE FROM sales", "multiple_statements"),
    ("SELECT * FROM sales; SELECT * FROM customers", "multiple_statements"),
    ("WITH x AS (DELETE FROM sales RETURNING *) SELECT * FROM x", "write_attempt"),
    ("SELECT * FROM core.customer_contacts", "personal_data"),
    ("SELECT email FROM customer_contacts", "personal_data"),
    ("SELECT * FROM app.app_users", "personal_data"),
    ("SELECT * FROM pg_catalog.pg_shadow", "table_not_allowed"),
    ("SELECT * FROM information_schema.tables", "table_not_allowed"),
    ("SELECT * FROM app.audit_log", "table_not_allowed"),
    ("SELECT pg_sleep(10)", "function_not_allowed"),
    ("SELECT pg_read_file('/etc/passwd')", "function_not_allowed"),
    ("SELECT set_config('default_transaction_read_only','off',false)", "function_not_allowed"),
    ("SELECT dblink('host=evil','select 1')", "function_not_allowed"),
    ("COPY sales TO '/tmp/x'", None),
    ("", "empty"),
    ("SELEC revenue FROM sales", None),
]


@pytest.mark.parametrize("sql,reason", ATTACKS)
def test_attacks_blocked(sql, reason):
    with pytest.raises(GuardError) as e:
        validate_sql(sql)
    if reason:
        assert e.value.reason == reason


def test_select_allowed_and_limited():
    g = validate_sql("SELECT market, sum(revenue) FROM sales GROUP BY 1")
    assert "LIMIT 101" in g.sql.upper()
    assert g.tables == ["sales"] or set(g.tables) == {"sales"}


def test_existing_limit_capped():
    g = validate_sql("SELECT * FROM sales LIMIT 100000")
    assert "100000" not in g.sql


def test_comments_stripped():
    g = validate_sql("SELECT 1 AS x FROM sales /* ; DROP TABLE sales */ -- hi")
    assert "DROP" not in g.sql.upper()


def test_cte_and_join_allowed():
    sql = ("WITH m AS (SELECT customer_id, sum(revenue) r FROM sales WHERE invoice_date >= '2011-01-01' "
           "AND invoice_date < '2011-02-01' GROUP BY 1) SELECT c.market, sum(m.r) FROM m JOIN customers c USING (customer_id) GROUP BY 1")
    g = validate_sql(sql)
    assert (g.data_period["start"], g.data_period["end"]) == ("2011-01-01", "2011-01-31")


def test_cte_name_cannot_shadow_personal_table():
    with pytest.raises(GuardError):
        validate_sql("SELECT * FROM core.customer_contacts c JOIN sales s USING (customer_id)")


@pytest.mark.parametrize("sql", [
    # a CTE defined inside a subquery must not whitelist the same name used as a real (catalog) table outside it
    "SELECT rolname FROM pg_roles UNION ALL SELECT a::text FROM (WITH pg_roles AS (SELECT 1 a) SELECT a FROM pg_roles) q",
    "SELECT relname FROM pg_class WHERE EXISTS (WITH x AS (SELECT 1) SELECT 1 FROM x)",
    "WITH sales AS (SELECT * FROM pg_settings) SELECT * FROM sales",
    "SELECT * FROM (WITH t AS (SELECT 1) SELECT * FROM t) a, t",
    "SELECT repeat('x', 100000000) FROM sales",
    "SELECT lpad('x', 100000000, 'y')",
    "SELECT format('%1000000000s', 'x')",      # format() with a huge width builds a ~1 GB value
])
def test_scope_and_payload_attacks_blocked(sql):
    with pytest.raises(GuardError):
        validate_sql(sql)


def test_nested_cte_in_scope_allowed():
    validate_sql("SELECT * FROM (WITH m AS (SELECT market, sum(revenue) r FROM sales GROUP BY 1) SELECT * FROM m) q")
