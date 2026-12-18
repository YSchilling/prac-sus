"""The deck's numbers stay sourced and current. Uses the stored lab facts; builds a draft deck
(plain layouts), since the TUM master is not in the repository."""
import os
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build  # noqa: E402
import check  # noqa: E402
import facts  # noqa: E402


class PresentationTests(unittest.TestCase):
    def test_build_types_no_number_into_slide_text(self):
        self.assertEqual(check.typed_numbers(), [])

    def test_a_typed_number_is_caught(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write(textwrap.dedent('''
                def build(f):
                    title = "Error 1.85 W on sut-01"
                    key = "v0_label"
            '''))
        try:
            self.assertEqual([text for _, text in check.typed_numbers(f.name)], ["Error 1.85 W on sut-01"])
        finally:
            os.unlink(f.name)

    def test_lab_facts_are_current(self):
        self.assertEqual(facts.lab_inputs(), facts.stored().get("lab_inputs"),
                         "an input of the lab facts changed: run make slides and commit presentation/facts.json")

    def test_every_number_on_the_draft_deck_is_sourced(self):
        f = facts.load()
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "draft.pptx")
            build.build(f, None, out).prs.save(out)
            self.assertEqual(check.check(out, f), [])


if __name__ == "__main__":
    unittest.main()
