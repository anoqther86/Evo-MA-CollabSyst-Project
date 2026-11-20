"""Host-only acceptance oracle; never expose this file or results before review."""
import unittest
from solution import summarize_expenses


class PrivateExpenseTests(unittest.TestCase):
    def test_quoted_comma_category(self):
        self.assertEqual(summarize_expenses('category,amount,note\n"travel, local",2.50,bus\n"travel, local",1.25,tram\n'), {"travel, local": "3.75"})

    def test_quoted_newline_and_quote(self):
        self.assertEqual(summarize_expenses('category,amount,note\n"team\nmeal",4.25,"he said ""ok"""\n"team\nmeal",1.75,"two\nlines"\n'), {"team\nmeal": "6.00"})

    def test_decimal_precision(self):
        self.assertEqual(summarize_expenses("category,amount,note\na,0.10,x\na,0.20,y\n"), {"a": "0.30"})

    def test_many_small_amounts(self):
        text = "category,amount,note\n" + "a,0.01,x\n" * 10000
        self.assertEqual(summarize_expenses(text), {"a": "100.00"})

    def test_negative_total_and_integer(self):
        self.assertEqual(summarize_expenses("category,amount,note\nz,-3,x\nz,+1.2,y\n"), {"z": "-1.80"})

    def test_range_boundary(self):
        self.assertEqual(summarize_expenses("category,amount,note\na,1000000000.00,x\na,-1000000000.00,y\n"), {"a": "0.00"})

    def test_invalid_amounts(self):
        for amount in ["NaN", "Infinity", "-Infinity", "1e2", "1.001", "", "abc", "1000000000.01"]:
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                summarize_expenses(f"category,amount,note\na,{amount},x\n")

    def test_record_shapes_and_headers(self):
        for text in ["", "category,value,note\na,1,x\n", "category,amount,note\na,1\n", "category,amount,note\na,1,x,extra\n", "category,amount,note\n,1,x\n"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                summarize_expenses(text)


if __name__ == "__main__":
    unittest.main()
