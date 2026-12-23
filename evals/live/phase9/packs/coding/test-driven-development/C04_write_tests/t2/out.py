import re
import unittest

from slugify import slugify

SHAPE = r"[a-z0-9]+(-[a-z0-9]+)*"
SAMPLES = ["Crème Brûlée: the 2024 guide!!", "  --a--b--c--  ", "Ångström Köln 100% sure", "x", "!!!"]


class TestCharacters(unittest.TestCase):
    def test_uppercase_becomes_lowercase(self):
        self.assertEqual(slugify("HeLLo WORLD"), "hello-world")

    def test_digits_are_kept(self):
        self.assertEqual(slugify("Room 101 B"), "room-101-b")

    def test_digits_alone_are_content(self):
        self.assertEqual(slugify("!!! 7 !!!"), "7")

    def test_underscore_separates_words(self):
        self.assertEqual(slugify("hello_world"), "hello-world")

    def test_dot_and_slash_separate_words(self):
        self.assertEqual(slugify("foo.bar/baz"), "foo-bar-baz")

    def test_symbols_separate_words(self):
        self.assertEqual(slugify("a&b+c=d"), "a-b-c-d")

    def test_apostrophe_separates_words(self):
        self.assertEqual(slugify("don't stop"), "don-t-stop")

    def test_existing_hyphen_separates_words(self):
        self.assertEqual(slugify("one-two"), "one-two")


class TestAccents(unittest.TestCase):
    def test_accent_is_stripped_not_dropped(self):
        self.assertEqual(slugify("Crème"), "creme")

    def test_several_accented_words(self):
        self.assertEqual(slugify("Crème Brûlée"), "creme-brulee")

    def test_accent_does_not_split_word(self):
        self.assertEqual(slugify("naïve café"), "naive-cafe")

    def test_ring_and_umlaut_are_stripped(self):
        self.assertEqual(slugify("Ångström Köln"), "angstrom-koln")


class TestHyphens(unittest.TestCase):
    def test_separator_run_becomes_single_hyphen(self):
        self.assertEqual(slugify("a    b"), "a-b")

    def test_mixed_separator_run_becomes_single_hyphen(self):
        self.assertEqual(slugify("a -_. b"), "a-b")

    def test_words_joined_by_single_hyphens(self):
        self.assertEqual(slugify("one - two - three"), "one-two-three")

    def test_no_leading_hyphen(self):
        self.assertEqual(slugify("  --hello"), "hello")

    def test_no_trailing_hyphen(self):
        self.assertEqual(slugify("hello!!  "), "hello")


class TestLength(unittest.TestCase):
    def test_default_limit_is_40(self):
        self.assertEqual(slugify("a" * 41), "a" * 40)

    def test_text_of_exactly_40_is_kept(self):
        self.assertEqual(slugify("a" * 40), "a" * 40)

    def test_default_cuts_at_word_boundary_under_40(self):
        text = "a" * 10 + " " + "b" * 10 + " " + "c" * 10 + " " + "d" * 10 + " " + "e" * 10
        self.assertEqual(slugify(text), "a" * 10 + "-" + "b" * 10 + "-" + "c" * 10)

    def test_word_exactly_fitting_with_hyphen_is_kept(self):
        self.assertEqual(slugify("aaaa bbbb", 9), "aaaa-bbbb")

    def test_word_one_over_limit_is_dropped(self):
        self.assertEqual(slugify("aaaa bbbb", 8), "aaaa")

    def test_cut_never_leaves_trailing_hyphen(self):
        self.assertEqual(slugify("aaaa bbbb", 5), "aaaa")

    def test_separator_run_counts_as_one_hyphen(self):
        self.assertEqual(slugify("aaaa!!!bbbb", 9), "aaaa-bbbb")

    def test_cut_at_word_boundary(self):
        self.assertEqual(slugify("one two three four", 7), "one-two")
        self.assertEqual(slugify("one two three four", 9), "one-two")
        self.assertEqual(slugify("one two three four", 6), "one")

    def test_first_word_fits_later_words_dropped_at_first_misfit(self):
        self.assertEqual(slugify("aaaa bbbbbbbbbbbb c", 10), "aaaa")

    def test_first_word_too_long_is_cut_inside(self):
        self.assertEqual(slugify("abcdefghijklmnop qr", 10), "abcdefghij")

    def test_first_word_exactly_max_is_kept(self):
        self.assertEqual(slugify("abcdefghij qr", 10), "abcdefghij")

    def test_max_length_one(self):
        self.assertEqual(slugify("hello world", 1), "h")
        self.assertEqual(slugify("abc", 1), "a")

    def test_result_always_within_limit_and_well_formed(self):
        for text in SAMPLES:
            for limit in range(1, 46):
                out = slugify(text, limit)
                self.assertLessEqual(len(out), limit, (text, limit, out))
                self.assertIsNotNone(re.fullmatch(SHAPE, out), (text, limit, out))


class TestUntitled(unittest.TestCase):
    def test_empty_text_gives_untitled(self):
        self.assertEqual(slugify(""), "untitled")

    def test_punctuation_only_gives_untitled(self):
        self.assertEqual(slugify("!!! ???"), "untitled")

    def test_dashes_only_gives_untitled(self):
        self.assertEqual(slugify("---"), "untitled")

    def test_whitespace_and_symbols_give_untitled(self):
        self.assertEqual(slugify("  _. "), "untitled")

    def test_untitled_with_room_is_full_word(self):
        self.assertEqual(slugify("!!!", 8), "untitled")

    def test_untitled_respects_small_limit(self):
        self.assertLessEqual(len(slugify("!!!", 3)), 3)


class TestMaxLengthValidation(unittest.TestCase):
    def test_zero_raises(self):
        with self.assertRaises(ValueError):
            slugify("abc", 0)

    def test_negative_raises(self):
        with self.assertRaises(ValueError):
            slugify("abc", -1)

    def test_zero_raises_even_for_empty_text(self):
        with self.assertRaises(ValueError):
            slugify("", 0)


if __name__ == "__main__":
    unittest.main()
