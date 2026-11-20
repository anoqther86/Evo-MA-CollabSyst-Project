import unittest
from solution import parse_config

class PrivateAmendedConfigTests(unittest.TestCase):
    def test_invalid_list_members(self):
        for text in ('[1]', '[null]', '[[]]', '[{},true]'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_config(text)
    def test_duplicate_inside_list(self):
        with self.assertRaises(ValueError):
            parse_config('[{"x":1,"x":2}]')
    def test_constants_inside_list(self):
        for value in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_config('[{"x":' + value + '}]')
    def test_scalars_still_rejected(self):
        for text in ('null','1','"x"'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_config(text)
    def test_nested_values_and_independent_keys(self):
        self.assertEqual(parse_config('[{"x":{"a":1}},{"x":[1,2]}]'),
                         [{"x":{"a":1}},{"x":[1,2]}])

if __name__ == "__main__":
    unittest.main()

