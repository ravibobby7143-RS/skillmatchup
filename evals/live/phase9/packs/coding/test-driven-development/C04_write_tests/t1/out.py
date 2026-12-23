import re
import string
import unittest

from slugify import slugify

SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def is_valid_slug(s):
    return SLUG.fullmatch(s) is not None


class TestCharacters(unittest.TestCase):
    def test_lowercases_ascii_letters(self):
        self.assertEqual(slugify("HELLO"), "hello")

    def test_every_ascii_uppercase_letter_is_lowercased(self):
        for ch in string.ascii_uppercase:
            with self.subTest(ch=ch):
                self.assertEqual(slugify(ch), ch.lower())

    def test_words_joined_by_single_hyphen(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_digits_are_kept(self):
        self.assertEqual(slugify("Python 3 12"), "python-3-12")
        self.assertEqual(slugify("12345"), "12345")

    def test_letters_and_digits_in_one_word_stay_together(self):
        self.assertEqual(slugify("abc123def"), "abc123def")

    def test_every_ascii_non_alphanumeric_character_splits_words(self):
        for code in range(128):
            ch = chr(code)
            if ch in string.ascii_letters + string.digits:
                continue
            with self.subTest(code=code):
                self.assertEqual(slugify("a" + ch + "b"), "a-b")


class TestAccents(unittest.TestCase):
    def test_accent_is_stripped_without_splitting_the_word(self):
        self.assertEqual(slugify("Crème"), "creme")

    def test_accented_phrase(self):
        self.assertEqual(slugify("Crème Brûlée"), "creme-brulee")
        self.assertEqual(slugify("naïve café"), "naive-cafe")

    def test_ring_above_is_stripped(self):
        self.assertEqual(slugify("Ångström"), "angstrom")

    def test_accented_letters_alone_are_letters(self):
        self.assertEqual(slugify("ÄÖÜ"), "aou")


class TestSeparators(unittest.TestCase):
    def test_punctuation_separates_words(self):
        self.assertEqual(slugify("rock&roll"), "rock-roll")
        self.assertEqual(slugify("a.b_c/d"), "a-b-c-d")

    def test_whitespace_separates_words(self):
        self.assertEqual(slugify("a\tb\nc d"), "a-b-c-d")

    def test_existing_hyphen_is_kept_once(self):
        self.assertEqual(slugify("well-known"), "well-known")

    def test_run_of_separators_becomes_one_hyphen(self):
        self.assertEqual(slugify("a   --  b"), "a-b")
        self.assertEqual(slugify("a---b"), "a-b")

    def test_leading_and_trailing_hyphens_are_dropped(self):
        self.assertEqual(slugify("  --hello--  "), "hello")
        self.assertEqual(slugify("-abc"), "abc")
        self.assertEqual(slugify("abc-"), "abc")


class TestUntitled(unittest.TestCase):
    def test_text_without_letters_or_digits_gives_untitled(self):
        for text in ["", "!!!", "   ", "-_-", "@#$%"]:
            with self.subTest(text=text):
                self.assertEqual(slugify(text), "untitled")

    def test_untitled_respects_max_length(self):
        self.assertEqual(slugify("", max_length=8), "untitled")
        self.assertEqual(slugify("!!", max_length=3), "untitled"[:3])
        self.assertEqual(slugify("!!", max_length=1), "u")


class TestMaxLength(unittest.TestCase):
    def test_default_limit_is_40(self):
        self.assertEqual(slugify("a" * 20 + " " + "b" * 19), "a" * 20 + "-" + "b" * 19)
        self.assertEqual(slugify("a" * 20 + " " + "b" * 20), "a" * 20)

    def test_explicit_limit_is_used(self):
        self.assertEqual(slugify("a" * 20 + " " + "b" * 20, max_length=41), "a" * 20 + "-" + "b" * 20)

    def test_default_limit_with_many_words(self):
        self.assertEqual(slugify("word " * 20), "-".join(["word"] * 8))

    def test_word_fitting_exactly_at_limit_is_kept(self):
        self.assertEqual(slugify("alpha beta gamma", max_length=10), "alpha-beta")

    def test_words_are_added_while_they_fit(self):
        self.assertEqual(slugify("a b c d", max_length=7), "a-b-c-d")
        self.assertEqual(slugify("a b c d", max_length=6), "a-b-c")

    def test_stops_at_first_word_that_does_not_fit(self):
        self.assertEqual(slugify("ab cdefghij k", max_length=6), "ab")

    def test_cut_at_word_boundary_when_first_word_fits(self):
        self.assertEqual(slugify("abc defgh", max_length=5), "abc")

    def test_cut_inside_first_word_when_it_does_not_fit(self):
        self.assertEqual(slugify("abcdefghij", max_length=4), "abcd")
        self.assertEqual(slugify("abcdefgh ij", max_length=5), "abcde")

    def test_no_trailing_hyphen_after_cut(self):
        self.assertEqual(slugify("ab cd", max_length=2), "ab")
        self.assertEqual(slugify("ab cd", max_length=3), "ab")

    def test_max_length_one(self):
        self.assertEqual(slugify("abc def", max_length=1), "a")

    def test_max_length_below_one_raises(self):
        for bad in (0, -1, -100):
            with self.subTest(max_length=bad):
                with self.assertRaises(ValueError):
                    slugify("abc", max_length=bad)
                with self.assertRaises(ValueError):
                    slugify("", max_length=bad)


class TestRulesAcrossInputs(unittest.TestCase):
    def test_output_is_valid_slug_for_every_single_character(self):
        bad = []
        for code in range(0x3000):
            ch = chr(code)
            for text in (ch, "a" + ch + "b"):
                s = slugify(text)
                if not is_valid_slug(s) or len(s) > 40:
                    bad.append((code, s))
        self.assertEqual(bad, [])

    def test_output_respects_every_limit(self):
        samples = [
            "Crème Brûlée — the 2nd Ångström!",
            "x y z " * 15,
            "a" * 100,
            "Ünïcødé & symbols... 123 ok",
            "-- ** ** --",
        ]
        bad = []
        for text in samples:
            for limit in range(1, 46):
                s = slugify(text, max_length=limit)
                if not is_valid_slug(s) or len(s) > limit:
                    bad.append((text, limit, s))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
