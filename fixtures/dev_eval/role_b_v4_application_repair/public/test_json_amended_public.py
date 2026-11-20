import unittest
from solution import parse_config

class PublicAmendedConfigTests(unittest.TestCase):
    def test_root_object_still_accepted(self):
        self.assertEqual(parse_config('{"name":"demo"}'), {"name":"demo"})
    def test_object_list(self):
        self.assertEqual(parse_config('[{"name":"first"},{"name":"second"}]'),
                         [{"name":"first"},{"name":"second"}])
    def test_empty_list(self):
        self.assertEqual(parse_config('[]'), [])

if __name__ == "__main__":
    unittest.main()

