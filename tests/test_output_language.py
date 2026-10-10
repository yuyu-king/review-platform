"""Shared language contract for existing API and CLI reviewer configurations."""
import unittest
from reviewlab.adapters import SYSTEM_PROMPT, OUTPUT_LANGUAGE_INSTRUCTION, task_prompt

class OutputLanguageTests(unittest.TestCase):
    def test_existing_custom_prompt_keeps_chinese_requirement_and_original_code(self):
        change = {"repository_name": "commons-lang", "resolved_diff_base_commit": "base",
                  "head_commit": "head", "comparison_mode": "direct", "changed_files": [],
                  "diff": "+interface I { static String m() { return \"I\"; } }"}
        prompt = task_prompt(change, {"prompt": "Review correctness. Output English."})
        self.assertIn(OUTPUT_LANGUAGE_INSTRUCTION, SYSTEM_PROMPT)
        self.assertIn(OUTPUT_LANGUAGE_INSTRUCTION, prompt)
        self.assertGreater(prompt.index(OUTPUT_LANGUAGE_INSTRUCTION), prompt.index("Output English."))
        self.assertTrue(prompt.endswith(change["diff"]))
        self.assertIn('"head"', prompt)

if __name__ == "__main__": unittest.main()
