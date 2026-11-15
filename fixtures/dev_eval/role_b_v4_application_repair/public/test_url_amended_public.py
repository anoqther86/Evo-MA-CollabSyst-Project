import unittest
from solution import add_query

class PublicReplacementQueryTests(unittest.TestCase):
    def test_replaced_key(self):
        self.assertEqual(add_query("https://example.org/p?q=old&page=1", [("q","new")]),
                         "https://example.org/p?page=1&q=new")
    def test_no_replacement(self):
        self.assertEqual(add_query("https://example.org/p?page=1", [("q","new")]),
                         "https://example.org/p?page=1&q=new")

if __name__ == "__main__":
    unittest.main()

