"""Negative controls for the offline host response checker."""
from pathlib import Path
import importlib.util
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("evaluate_prompts",ROOT/"tools"/"evaluate-prompts.py")
checks=importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)


class PromptTests(unittest.TestCase):
    def setUp(self):
        self.case=dict(name="A",expected_behavior="No unverified claim",must_not_include=["100%"],
                       must_include=[["资料","证据"]],must_include_final=["茶壶"],final_copy_required=True)
        self.row=dict(name="A",response="没有证据支持 100%。\n茶壶",final_copy="茶壶")

    def test_l02_scenario_sets(self):
        a=checks.indexed(checks.read(ROOT/"examples"/"test-prompts.json"))
        b=checks.indexed(checks.read(ROOT/"examples"/"multi-turn.json"))
        self.assertEqual((len(a),len(b),len(set(a)&set(b))),(31,6,0))

    def test_l02_index_integrity(self):
        for rows in ([],[self.row,self.row],[dict(self.row,name="B")],
                     [self.row,dict(self.row,name="B")]):
            with self.assertRaises(ValueError):
                checks.evaluate([self.case],rows)

    def test_a7_explanation_versus_final(self):
        issues=lambda **kw:checks.evaluate([self.case],[{**self.row,**kw}])[0]["issues"]
        self.assertFalse(issues())
        self.assertTrue(issues(final_copy=""))
        self.assertTrue(issues(final_copy="100%"))
        self.assertTrue(issues(final_copy="茶壶。"))
        self.assertTrue(issues(response="茶壶"))
        self.assertTrue(checks.evaluate([dict(self.case,blocked=True)],[self.row])[0]["issues"])


if __name__=="__main__":
    unittest.main()
