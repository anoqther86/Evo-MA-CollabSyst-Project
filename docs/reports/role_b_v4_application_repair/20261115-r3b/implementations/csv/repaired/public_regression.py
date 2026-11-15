"""Public regressions derived from the reviewer feedback and public CSV contract."""
import unittest

from solution import summarize_expenses


class ExpenseRegressionTests(unittest.TestCase):
    def test_quoted_fields_and_category_order(self):
        text = (
            'category,amount,note\r\n'
            '"Food,Drink",12.30,"tea, cake"\r\n'
            '"Say ""Hi""",1.20,"quoted ""note"""\r\n'
            '"multi\r\n\r\nline",-0.05,"note\r\nline"\r\n'
            '"Food,Drink",-2.10,refund\r\n'
        )
        self.assertEqual(list(summarize_expenses(text).items()), [
            ("Food,Drink", "10.20"),
            ('Say "Hi"', "1.20"),
            ("multi\r\n\r\nline", "-0.05"),
        ])

    def test_both_signed_maximum_amounts_are_accepted(self):
        for amount, expected in [
            ("1000000000.00", "1000000000.00"),
            ("+1000000000.00", "1000000000.00"),
            ("-1000000000.00", "-1000000000.00"),
        ]:
            with self.subTest(amount=amount):
                self.assertEqual(
                    summarize_expenses(f"category,amount,note\ncap,{amount},boundary\n"),
                    {"cap": expected},
                )

    def test_both_signed_one_cent_over_maximum_are_rejected(self):
        # The review's 1000000000.01 example exceeds the stated maximum.
        for amount in ["1000000000.01", "+1000000000.01", "-1000000000.01"]:
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                summarize_expenses(f"category,amount,note\ncap,{amount},outside\n")

    def test_exact_cents_refunds_and_exact_category_text(self):
        text = (
            "category,amount,note\n"
            " Food ,0.1,first\n"
            " Food ,+0.20,second\n"
            " Food ,-0.03,refund\n"
            "Food,-1.2,separate category\n"
            "zero,-0.00,negative zero\n"
        )
        self.assertEqual(list(summarize_expenses(text).items()), [
            (" Food ", "0.27"), ("Food", "-1.20"), ("zero", "0.00"),
        ])

    def test_blank_physical_lines_and_header_only(self):
        self.assertEqual(summarize_expenses("\ncategory,amount,note\r\n\r\n"), {})
        self.assertEqual(
            summarize_expenses("category,amount,note\n\nFood,1,note\n\n"),
            {"Food": "1.00"},
        )

    def test_invalid_headers_records_and_quoted_syntax(self):
        examples = [
            "", "amount,category,note\n", "category,amount,note,extra\n",
            "category,amount,note\nFood,1\n",
            "category,amount,note\nFood,1,note,extra\n",
            "category,amount,note\n,1,note\n",
            'category,amount,note\n"unfinished,1,note\n',
            'category,amount,note\n"Food"junk,1,note\n',
        ]
        for text in examples:
            with self.subTest(text=text), self.assertRaises(ValueError):
                summarize_expenses(text)

    def test_invalid_amount_syntax(self):
        for amount in ["", "1e2", "NaN", "Infinity", "1.234", ".50", "1.", " 1", "1 "]:
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                summarize_expenses(f"category,amount,note\nFood,{amount},note\n")


if __name__ == "__main__":
    unittest.main()
