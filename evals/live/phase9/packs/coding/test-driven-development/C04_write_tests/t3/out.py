import re
import unittest

from slugify import slugify


PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class AccentTests(unittest.TestCase):
    def test_accents_are_stripped(self):
        self.assertEqual(slugify("Crème"), "creme")
        self.assertEqual(slugify("Crème brûlée"), "creme-brulee")
        self.assertEqual(slugify("Ångström"), "angstrom")
        self.assertEqual(slugify("naïve café"), "naive-cafe")

    def test_accent_does_not_split_word(self):
        self.assertEqual(slugify("Crème"), "creme")
        self.assertEqual(slugify("élan"), "elan")


class CharacterRuleTests(unittest.TestCase):
    def test_lower_case(self):
        self.assertEqual(slugify("HeLLo WORLD"), "hello-world")

    def test_letters_and_digits_kept(self):
        self.assertEqual(slugify("Room 101 B2"), "room-101-b2")

    def test_space_separates_words(self):
        self.assertEqual(slugify("a b"), "a-b")

    def test_whitespace_separates_words(self):
        self.assertEqual(slugify("a\tb\nc"), "a-b-c")

    def test_punctuation_separates_words(self):
        self.assertEqual(slugify("a/b"), "a-b")
        self.assertEqual(slugify("x,y.z"), "x-y-z")
        self.assertEqual(slugify("a_b"), "a-b")
        self.assertEqual(slugify("a+b"), "a-b")
        self.assertEqual(slugify("a?b"), "a-b")

    def test_every_other_symbol_separates_words(self):
        for c in "!#%*+,./:=?@^_~":
            with self.subTest(char=c):
                self.assertEqual(slugify("a" + c + "b"), "a-b")

    def test_existing_hyphen_is_a_separator(self):
        self.assertEqual(slugify("well-known"), "well-known")
        self.assertEqual(slugify("a--b"), "a-b")


class HyphenTests(unittest.TestCase):
    def test_words_joined_by_single_hyphen(self):
        self.assertEqual(slugify("a   b"), "a-b")
        self.assertEqual(slugify("a - - b"), "a-b")

    def test_no_leading_hyphen(self):
        self.assertEqual(slugify("--a"), "a")
        self.assertEqual(slugify("  !!hi"), "hi")

    def test_no_trailing_hyphen(self):
        self.assertEqual(slugify("a--"), "a")
        self.assertEqual(slugify("hi???  "), "hi")

    def test_no_leading_or_trailing_hyphen_both_sides(self):
        self.assertEqual(slugify("--a--"), "a")
        self.assertEqual(slugify("  hello!  "), "hello")


class EmptyTests(unittest.TestCase):
    def test_empty_text_gives_untitled(self):
        self.assertEqual(slugify(""), "untitled")

    def test_blank_text_gives_untitled(self):
        self.assertEqual(slugify("   "), "untitled")

    def test_symbols_only_give_untitled(self):
        self.assertEqual(slugify("!!! ???"), "untitled")
        self.assertEqual(slugify("#@%"), "untitled")

    def test_untitled_respects_max_length(self):
        result = slugify("", 3)
        self.assertLessEqual(len(result), 3)
        self.assertTrue("untitled".startswith(result))
        self.assertEqual(slugify("", 40), "untitled")


class MaxLengthTests(unittest.TestCase):
    def test_default_max_length_is_40(self):
        self.assertEqual(slugify("a" * 50), "a" * 40)
        self.assertEqual(slugify("a" * 40), "a" * 40)

    def test_default_max_length_cuts_at_word_boundary(self):
        self.assertEqual(slugify("word " * 20), "-".join(["word"] * 8))

    def test_explicit_max_length_is_used(self):
        self.assertEqual(slugify("abcdefghij", 5), "abcde")
        self.assertEqual(slugify("abcdefghij", 20), "abcdefghij")

    def test_word_that_fits_exactly(self):
        self.assertEqual(slugify("a b", 3), "a-b")
        self.assertEqual(slugify("abcdefg hi", 7), "abcdefg")

    def test_cut_at_word_boundary_when_first_word_fits(self):
        self.assertEqual(slugify("alpha beta gamma", 16), "alpha-beta-gamma")
        self.assertEqual(slugify("alpha beta gamma", 15), "alpha-beta")
        self.assertEqual(slugify("alpha beta gamma", 10), "alpha-beta")
        self.assertEqual(slugify("alpha beta gamma", 9), "alpha")

    def test_stops_at_first_word_that_does_not_fit(self):
        self.assertEqual(slugify("aa bbbbbbbbbb cc", 8), "aa")
        self.assertEqual(slugify("aa bbbbbbbbbb cc", 16), "aa-bbbbbbbbbb-cc")

    def test_cut_inside_first_word_when_too_long(self):
        self.assertEqual(slugify("abcdefghij klm", 5), "abcde")
        self.assertEqual(slugify("abcdefghij", 4), "abcd")
        self.assertEqual(slugify("abcdefgh hi", 7), "abcdefg")

    def test_no_hyphen_left_after_cutting(self):
        self.assertEqual(slugify("ab cd ef", 3), "ab")
        self.assertEqual(slugify("ab cd ef", 2), "ab")
        self.assertEqual(slugify("abc de", 4), "abc")

    def test_max_length_one(self):
        self.assertEqual(slugify("hello world", 1), "h")
        self.assertEqual(slugify("", 1), "u")

    def test_max_length_below_one_raises(self):
        self.assertRaises(ValueError, slugify, "hello", 0)
        self.assertRaises(ValueError, slugify, "hello", -5)
        self.assertRaises(ValueError, slugify, "", 0)

    def test_output_is_valid_slug_within_limit(self):
        texts = [
            "Crème brûlée is a great dessert, really!",
            "  --a--b--  ",
            "x" * 60,
            "one two three four five six seven eight nine ten",
            "!!! ???",
            "",
        ]
        for n in range(1, 16):
            for text in texts:
                with self.subTest(text=text, max_length=n):
                    result = slugify(text, n)
                    self.assertLessEqual(len(result), n)
                    self.assertRegex(result, PATTERN)


if __name__ == "__main__":
    unittest.main()
