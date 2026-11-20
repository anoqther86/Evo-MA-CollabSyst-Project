"""Public regressions derived from the JSON specification and review feedback."""

import unittest

from solution import parse_config


class ParseConfigPublicRegressions(unittest.TestCase):
    def test_root_duplicate_keys_rejected_even_when_values_are_equal(self):
        for document in ('{"a": 1, "a": 2}', '{"a": 1, "a": 1}'):
            with self.subTest(document=document):
                with self.assertRaises(ValueError):
                    parse_config(document)

    def test_nested_duplicate_keys_rejected_in_objects_and_lists(self):
        documents = (
            '{"outer": {"a": 1, "a": 2}}',
            '{"items": [{"a": null, "a": null}]}',
            '{"outer": {"items": [{"a": false, "a": false}]}}',
        )
        for document in documents:
            with self.subTest(document=document):
                with self.assertRaises(ValueError):
                    parse_config(document)

    def test_same_key_in_separate_objects_is_allowed(self):
        self.assertEqual(
            parse_config(
                '{"left": {"shared": 1}, "right": {"shared": 2}, '
                '"items": [{"shared": 3}, {"shared": 4}]}'
            ),
            {
                "left": {"shared": 1},
                "right": {"shared": 2},
                "items": [{"shared": 3}, {"shared": 4}],
            },
        )

    def test_ordinary_values_are_preserved(self):
        self.assertEqual(
            parse_config(
                '{"text": "\\u96ea", "values": [1, -2.5, true, false, null], '
                '"nested": {"empty": []}}'
            ),
            {
                "text": "\u96ea",
                "values": [1, -2.5, True, False, None],
                "nested": {"empty": []},
            },
        )

    def test_named_nonfinite_tokens_rejected_at_nested_depths(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            for template in ('{"value": TOKEN}', '{"items": [{"value": TOKEN}]}'):
                document = template.replace("TOKEN", token)
                with self.subTest(document=document):
                    with self.assertRaises(ValueError):
                        parse_config(document)

    def test_original_object_only_root_policy(self):
        for document in ("[]", "[{}]", '"text"', "1", "true", "null"):
            with self.subTest(document=document):
                with self.assertRaises(ValueError):
                    parse_config(document)

    def test_invalid_syntax_raises_value_error(self):
        for document in ('{"a":}', '{"a": 1,}', '{"a": 1} trailing'):
            with self.subTest(document=document):
                with self.assertRaises(ValueError):
                    parse_config(document)


if __name__ == "__main__":
    unittest.main()
