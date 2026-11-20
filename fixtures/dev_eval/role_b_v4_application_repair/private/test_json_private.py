import unittest
from solution import parse_config

class PrivateConfigTests(unittest.TestCase):
    def test_duplicate_top_level(self):
        with self.assertRaises(ValueError):
            parse_config('{"timeout":1,"timeout":2}')
    def test_duplicate_nested(self):
        for text in ['{"outer":{"x":1,"x":2}}', '{"outer":[{"x":1,"x":2}]}']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_config(text)
    def test_nonfinite_constants(self):
        for value in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_config('{"x":' + value + '}')
    def test_root_must_be_object(self):
        for text in ('[]', 'null', '"text"', 'true', '1'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_config(text)
    def test_same_key_different_objects_is_valid(self):
        self.assertEqual(parse_config('{"a":{"x":1},"b":{"x":2}}'), {"a":{"x":1},"b":{"x":2}})
    def test_unicode_and_finite_numbers(self):
        self.assertEqual(parse_config('{"城市":"香港","v":-0.25,"n":12345678901234567890}'),
                         {"城市":"香港","v":-0.25,"n":12345678901234567890})

if __name__ == "__main__":
    unittest.main()

