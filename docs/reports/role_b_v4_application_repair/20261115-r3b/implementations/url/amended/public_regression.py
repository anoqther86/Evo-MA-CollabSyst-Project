"""Public regressions for the clarified query-key replacement policy."""

import unittest

from solution import add_query


class AddQueryPublicRegression(unittest.TestCase):
    def test_replaces_existing_key(self):
        self.assertEqual(
            add_query("https://example.org/p?q=old&page=1", [("q", "new")]),
            "https://example.org/p?page=1&q=new",
        )

    def test_preserves_repeated_keys_blanks_and_pair_order(self):
        self.assertEqual(
            add_query(
                "https://example.org/p?q=old&a=1&q=&a=&b=2&q=last",
                [("q", "first"), ("q", ""), ("c", "3"), ("q", "second")],
            ),
            "https://example.org/p?a=1&a=&b=2&q=first&q=&c=3&q=second",
        )

    def test_matches_decoded_keys_and_empty_keys(self):
        self.assertEqual(
            add_query(
                "https://example.org/p?%71=old&=old-empty&keep=&q=older",
                [("q", "new"), ("", ""), ("", "new-empty")],
            ),
            "https://example.org/p?keep=&q=new&=&=new-empty",
        )

    def test_encodes_existing_and_new_values_once(self):
        self.assertEqual(
            add_query(
                "https://example.org/p?k%20ey=old&keep=%252B%2B+%26%3D#frag",
                [("k ey", "new"), ("raw", "%2B+ &=café")],
            ),
            "https://example.org/p?keep=%252B%2B+%26%3D&k+ey=new"
            "&raw=%252B%2B+%26%3Dcaf%C3%A9#frag",
        )

    def test_empty_params_preserves_all_existing_pairs(self):
        self.assertEqual(
            add_query("https://example.org/p?a=1&a=&empty&b=%2B+%26", []),
            "https://example.org/p?a=1&a=&empty=&b=%2B+%26",
        )

    def test_preserves_userinfo(self):
        self.assertEqual(
            add_query("https://user:pass@example.org/p?x=1#frag", [("x", "2")]),
            "https://user:pass@example.org/p?x=2#frag",
        )

    def test_preserves_mixed_case_scheme_and_other_components(self):
        self.assertEqual(
            add_query(
                "HtTpS://user:pass@Example.org:8443/a%2Fb;tag?x=1#Frag%20part",
                [("x", "2")],
            ),
            "HtTpS://user:pass@Example.org:8443/a%2Fb;tag?x=2#Frag%20part",
        )

    def test_adds_query_before_fragment(self):
        self.assertEqual(
            add_query("https://example.org/p#anchor", [("q", "a b"), ("q", "")]),
            "https://example.org/p?q=a+b&q=#anchor",
        )


if __name__ == "__main__":
    unittest.main()
