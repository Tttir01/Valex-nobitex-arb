"""Static release-gate tests for the autonomous READ-ONLY/PAPER workflow."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "arbitrage-autonomous-agent.yml"


def step_block(source: str, step_name: str) -> str:
    marker = f"      - name: {step_name}\n"
    if marker not in source:
        raise AssertionError(f"workflow step missing: {step_name}")
    tail = source.split(marker, 1)[1]
    next_step = tail.find("\n      - name: ")
    return tail if next_step < 0 else tail[:next_step]


class AutonomousWorkflowSafetyContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = WORKFLOW.read_text(encoding="utf-8")

    def test_cross_exchange_paper_requires_durable_database(self):
        block = step_block(self.source, "Run READ-ONLY cross-exchange scan")
        self.assertIn('PAPER_MODE: "true"', block)
        self.assertIn('ENABLE_LIVE_TRADING: "false"', block)
        self.assertIn('PAPER_DB_REQUIRED: "true"', block)

    def test_single_exchange_triangle_paper_requires_durable_database(self):
        block = step_block(self.source, "Run READ-ONLY single-exchange triangular scan")
        self.assertIn('PAPER_MODE: "true"', block)
        self.assertIn('ENABLE_LIVE_TRADING: "false"', block)
        self.assertIn('TRIANGLE_PAPER_DB_REQUIRED: "true"', block)

    def test_cross_exchange_and_single_exchange_scans_remain_separate(self):
        self.assertIn("Run READ-ONLY cross-exchange scan", self.source)
        self.assertIn("Run READ-ONLY single-exchange triangular scan", self.source)
        offline_tests = step_block(self.source, "Run full offline regression suite")
        self.assertNotIn("SUPABASE_DB_URL: ${{ secrets.SUPABASE_DB_URL }}", offline_tests)


    def test_postgres_paper_fixtures_never_target_operational_database(self):
        workflow = self.source
        for step_name in (
            "Verify durable paper retry idempotency (fresh Python process, isolated fixture)",
            "Verify three-leg PostgreSQL transaction (rollback-only fixture)",
        ):
            block = step_block(workflow, step_name)
            self.assertIn("SUPABASE_TEST_DB_URL: ${{ secrets.SUPABASE_TEST_DB_URL }}", block)
            self.assertNotIn("SUPABASE_DB_URL: ${{ secrets.SUPABASE_DB_URL }}", block)

        idempotency = (ROOT / "unpacked" / "scripts" / "test_paper_store_idempotency.py").read_text(encoding="utf-8")
        triangle = (ROOT / "unpacked" / "scripts" / "test_triangle_paper_postgres_integration.py").read_text(encoding="utf-8")
        self.assertIn('os.getenv("SUPABASE_TEST_DB_URL"', idempotency)
        self.assertIn('os.getenv("SUPABASE_TEST_DB_URL"', triangle)
        self.assertNotIn('os.getenv("SUPABASE_DB_URL"', idempotency)
        self.assertNotIn('os.getenv("SUPABASE_DB_URL"', triangle)

    def test_postgres_fixture_steps_are_gated_by_dedicated_test_database(self):
        gate = step_block(self.source, "Detect dedicated PostgreSQL test database")
        self.assertIn("SUPABASE_TEST_DB_URL: ${{ secrets.SUPABASE_TEST_DB_URL }}", gate)
        self.assertIn('echo "configured=true" >> "$GITHUB_OUTPUT"', gate)
        self.assertIn('echo "configured=false" >> "$GITHUB_OUTPUT"', gate)
        for step_name in (
            "Verify durable paper retry idempotency (fresh Python process, isolated fixture)",
            "Verify three-leg PostgreSQL transaction (rollback-only fixture)",
        ):
            block = step_block(self.source, step_name)
            self.assertIn("if: steps.postgres-test-db.outputs.configured == 'true'", block)
        skipped = step_block(self.source, "Report PostgreSQL integration checks skipped")
        self.assertIn("if: steps.postgres-test-db.outputs.configured == 'false'", skipped)
        self.assertIn("operational", skipped)

    def test_order_journal_integration_uses_a_dedicated_test_database(self):
        test_source = (ROOT / "unpacked" / "tests" / "test_postgres_order_store_integration.py").read_text(encoding="utf-8")
        validation_workflow = (ROOT / ".github" / "workflows" / "test-python.yml").read_text(encoding="utf-8")
        self.assertIn('os.getenv("SUPABASE_TEST_DB_URL"', test_source)
        self.assertIn("PostgresExchangeOrderStore(dsn=TEST_DATABASE_URL)", test_source)
        self.assertNotIn('os.getenv("SUPABASE_DB_URL"', test_source)
        self.assertIn("SUPABASE_TEST_DB_URL: ${{ secrets.SUPABASE_TEST_DB_URL }}", validation_workflow)
        self.assertNotIn("SUPABASE_DB_URL: ${{ secrets.SUPABASE_DB_URL }}", validation_workflow)

if __name__ == "__main__":
    unittest.main()
