import unittest

from finlight_client.models import Source


class TestSource(unittest.TestCase):
    def test_missing_is_content_available_defaults_to_false(self):
        # The API omits isContentAvailable for keys without content access.
        source = Source.model_validate(
            {"domain": "example.com", "isDefaultSource": True}
        )
        self.assertEqual(source.domain, "example.com")
        self.assertFalse(source.isContentAvailable)
        self.assertTrue(source.isDefaultSource)

    def test_explicit_is_content_available_is_kept(self):
        source = Source.model_validate(
            {"domain": "example.com", "isContentAvailable": True, "isDefaultSource": False}
        )
        self.assertTrue(source.isContentAvailable)
        self.assertFalse(source.isDefaultSource)


if __name__ == "__main__":
    unittest.main()
