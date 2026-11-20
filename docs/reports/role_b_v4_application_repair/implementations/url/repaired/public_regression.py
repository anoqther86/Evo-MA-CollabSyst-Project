"""Public regressions derived from the URL specification and review feedback."""

import unittest

from solution import add_query


class AddQueryPublicRegressions(unittest.TestCase):
    def test_ordered_repetitions_blanks_and_old_new_collisions(self):
        self.assertEqual(
            add_query(
                "https://example.com/p?a=1&b=&a=2",
                [("a", "3"), ("a", ""), ("c", "4")],
            ),
            "https://example.com/p?a=1&b=&a=2&a=3&a=&c=4",
        )

    def test_percent_encoded_delimiters_are_decoded_and_encoded_once(self):
        self.assertEqual(
            add_query("https://example.com/p?value=%26", [("new", "value")]),
            "https://example.com/p?value=%26&new=value",
        )

    def test_literal_percent_sequences_and_plus_signs_survive(self):
        url = (
            "https://example.com/p?amp=%26&literal=%2526"
            "&plus=%2B&literal_plus=%252B&space=a+b&unicode=%E9%9B%AA"
        )
        self.assertEqual(add_query(url, []), url)

    def test_new_keys_and_values_are_form_encoded(self):
        self.assertEqual(
            add_query(
                "https://example.com/p",
                [("na&me", "a&b=c+#/%"), ("unicode", "\u96ea"), ("space", "a b")],
            ),
            "https://example.com/p?na%26me=a%26b%3Dc%2B%23%2F%25"
            "&unicode=%E9%9B%AA&space=a+b",
        )

    def test_original_scheme_authority_path_and_fragment_are_preserved(self):
        self.assertEqual(
            add_query(
                "HtTpS://User:Pass@EXAMPLE.COM:8443/A%2Fb;v?x=%26#Frag%20Text",
                [("q", "one two")],
            ),
            "HtTpS://User:Pass@EXAMPLE.COM:8443/A%2Fb;v?x=%26&q=one+two#Frag%20Text",
        )

    def test_empty_params_preserve_repeated_and_blank_pairs(self):
        self.assertEqual(
            add_query("https://example.com/p?a=1&blank=&a=2&flag#section", []),
            "https://example.com/p?a=1&blank=&a=2&flag=#section",
        )

    def test_existing_space_encoding_may_normalize_without_changing_meaning(self):
        self.assertEqual(
            add_query("https://example.com/p?value=a%20b", [("next", "+")]),
            "https://example.com/p?value=a+b&next=%2B",
        )


if __name__ == "__main__":
    unittest.main()
