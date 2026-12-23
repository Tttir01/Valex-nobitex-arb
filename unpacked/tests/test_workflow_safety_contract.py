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


if __name__ == "__main__":
    unittest.main()
