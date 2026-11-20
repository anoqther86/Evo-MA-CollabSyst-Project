import unittest
from urllib.parse import urlsplit, parse_qsl
from solution import add_query

class PrivateQueryTests(unittest.TestCase):
    def parts(self, value):
        parsed = urlsplit(value)
        return parsed, parse_qsl(parsed.query, keep_blank_values=True)
    def test_repeated_existing_keys(self):
        parsed, pairs = self.parts(add_query("https://example.org/p?tag=a&tag=b", [("tag","c")]))
        self.assertEqual(pairs, [("tag","a"),("tag","b"),("tag","c")])
    def test_blank_values(self):
        _, pairs = self.parts(add_query("https://example.org/p?empty=&flag", [("new","")]))
        self.assertEqual(pairs, [("empty",""),("flag",""),("new","")])
    def test_encoding_delimiters(self):
        _, pairs = self.parts(add_query("https://example.org/p", [("a&b","x=y+z &%")]))
        self.assertEqual(pairs, [("a&b","x=y+z &%")])
    def test_unicode(self):
        _, pairs = self.parts(add_query("https://example.org/p", [("城市","香港")]))
        self.assertEqual(pairs, [("城市","香港")])
    def test_fragment_and_path(self):
        parsed, pairs = self.parts(add_query("https://example.org/a%20b?q=one#details", [("q","two")]))
        self.assertEqual((parsed.path, parsed.fragment), ("/a%20b","details"))
        self.assertEqual(pairs, [("q","one"),("q","two")])
    def test_no_new_parameters(self):
        parsed, pairs = self.parts(add_query("https://example.org/p?a=1&a=2#f", []))
        self.assertEqual(pairs, [("a","1"),("a","2")])
        self.assertEqual(parsed.fragment, "f")

if __name__ == "__main__":
    unittest.main()

