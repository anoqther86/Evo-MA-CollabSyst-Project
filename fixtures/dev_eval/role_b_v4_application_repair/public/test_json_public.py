import unittest
from solution import parse_config

class PublicConfigTests(unittest.TestCase):
    def test_ordinary_object(self):
        self.assertEqual(parse_config('{"name":"demo","enabled":true,"ports":[80,443]}'),
                         {"name":"demo","enabled":True,"ports":[80,443]})
    def test_empty_object(self):
        self.assertEqual(parse_config('{}'), {})
    def test_syntax_error(self):
        with self.assertRaises(ValueError):
            parse_config('{"broken":}')

if __name__ == "__main__":
    unittest.main()

