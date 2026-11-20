"""Public smoke tests. Run with solution.py on PYTHONPATH."""
import unittest
from solution import summarize_expenses


class PublicExpenseTests(unittest.TestCase):
    def test_simple_grouping(self):
        text = "category,amount,note\nfood,12.50,lunch\ntravel,8.00,bus\nfood,2.50,tea\n"
        actual = summarize_expenses(text)
        self.assertEqual(actual, {"food": "15.00", "travel": "8.00"})
        self.assertEqual(list(actual), ["food", "travel"])

    def test_refund(self):
        self.assertEqual(summarize_expenses("category,amount,note\nfood,10.00,buy\nfood,-3.25,refund\n"), {"food": "6.75"})

    def test_header_only(self):
        self.assertEqual(summarize_expenses("category,amount,note\n"), {})


if __name__ == "__main__":
    unittest.main()
