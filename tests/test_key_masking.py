"""API keys show only a provider prefix and their last 4 characters."""

import unittest


class KeyMaskingTests(unittest.TestCase):
    def test_masks_keep_no_secret_characters_from_the_front(self):
        from backend.settings_manager import _mask_key

        self.assertEqual(_mask_key("sk-proj-HB" + "x" * 40 + "iE8A"), "sk-proj-...iE8A")
        self.assertEqual(_mask_key("sk-ant-api03-" + "y" * 40 + "ABCD"), "sk-ant-api03-...ABCD")
        self.assertEqual(_mask_key("unknownformat" + "z" * 20 + "9999"), "...9999")
        self.assertEqual(_mask_key("short"), "****")


if __name__ == "__main__":
    unittest.main()
