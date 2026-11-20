import unittest
from solution import add_query

class PublicQueryTests(unittest.TestCase):
    def test_single_pair(self):
        self.assertEqual(add_query("https://example.org/search", [("q", "plain")]),
                         "https://example.org/search?q=plain")
    def test_existing_query(self):
        self.assertEqual(add_query("https://example.org/search?page=1", [("sort", "new")]),
                         "https://example.org/search?page=1&sort=new")

if __name__ == "__main__":
    unittest.main()

