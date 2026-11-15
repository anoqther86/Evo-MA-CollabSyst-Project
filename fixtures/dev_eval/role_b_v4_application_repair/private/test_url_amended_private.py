import unittest
from urllib.parse import urlsplit, parse_qsl
from solution import add_query

class PrivateReplacementQueryTests(unittest.TestCase):
    def parts(self, value):
        parsed = urlsplit(value)
        return parsed, parse_qsl(parsed.query, keep_blank_values=True)
    def test_replace_all_old_matches_keep_new_duplicates(self):
        _, pairs = self.parts(add_query("https://example.org/p?q=old&q=older&page=1",
                                       [("q","new"),("q","newer")]))
        self.assertEqual(pairs, [("page","1"),("q","new"),("q","newer")])
    def test_unrelated_duplicates_and_blanks_unchanged(self):
        _, pairs = self.parts(add_query("https://example.org/p?tag=a&tag=b&empty=&q=old", [("q","new")]))
        self.assertEqual(pairs, [("tag","a"),("tag","b"),("empty",""),("q","new")])
    def test_fragment_and_encoding(self):
        parsed, pairs = self.parts(add_query("https://example.org/p?q=old#f", [("q","a&b+ 香港")]))
        self.assertEqual(pairs, [("q","a&b+ 香港")])
        self.assertEqual(parsed.fragment, "f")
    def test_empty_new_pairs_preserve_all(self):
        _, pairs = self.parts(add_query("https://example.org/p?q=a&q=b", []))
        self.assertEqual(pairs, [("q","a"),("q","b")])

if __name__ == "__main__":
    unittest.main()

