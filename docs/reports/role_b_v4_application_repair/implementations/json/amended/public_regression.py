"""Public regressions for the amended JSON configuration root requirement."""

import unittest

from solution import parse_config


class ParseConfigPublicRegression(unittest.TestCase):
    def test_accepts_empty_list_root(self):
        self.assertEqual(parse_config("[]"), [])

    def test_accepts_list_of_objects(self):
        self.assertEqual(
            parse_config('[{"name":"first"},{"name":"second"}]'),
            [{"name": "first"}, {"name": "second"}],
        )

    def test_rejects_non_object_list_members(self):
        for text in ('[1]', '[{"a":1}, 2]', '[null]', '[[]]', '[true]'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_config(text)

    def test_preserves_nested_values(self):
        expected = {"nested": [1, False, None, {"text": "你好", "ratio": 1.5}]}
        self.assertEqual(
            parse_config('{"nested":[1,false,null,{"text":"你好","ratio":1.5}]}'),
            expected,
        )
        self.assertEqual(
            parse_config('[{"nested":[1,false,null,{"text":"你好","ratio":1.5}]}]'),
            [expected],
        )

    def test_rejects_other_root_types(self):
        for text in ('1', '"text"', 'null', 'true', 'false'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_config(text)

    def test_rejects_duplicate_keys_in_list_objects(self):
        for text in ('[{"a":1,"a":1}]', '[{"nested":{"a":1,"a":2}}]'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_config(text)

    def test_rejects_nonstandard_constants_in_list_objects(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                parse_config('[{"value":' + token + '}]')

    def test_rejects_invalid_json_syntax(self):
        with self.assertRaises(ValueError):
            parse_config('[{"a":1},]')


if __name__ == "__main__":
    unittest.main()
