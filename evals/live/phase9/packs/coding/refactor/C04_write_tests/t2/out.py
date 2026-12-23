import re
import unittest

from slugify import slugify

VALID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class SlugifyTests(unittest.TestCase):

    def assertSlug(self, text, expected, max_length=40):
        self.assertEqual(slugify(text, max_length), expected, repr((text, max_length)))

    def test_lowercases(self):
        self.assertSlug("HELLO World", "hello-world")

    def test_digits_kept(self):
        self.assertSlug("Version 2.0 release", "version-2-0-release")
        self.assertSlug("abc123", "abc123")
        self.assertSlug("7", "7")

    def test_words_joined_by_single_hyphen(self):
        self.assertSlug("a   b", "a-b")
        self.assertSlug("a - - b", "a-b")
        self.assertSlug("a--b", "a-b")
        self.assertSlug("a b c", "a-b-c")
        self.assertSlug("hello", "hello")

    def test_accents_stripped_not_split(self):
        self.assertSlug("Cr\u00e8me", "creme")
        self.assertSlug("CR\u00c8ME", "creme")
        self.assertSlug("Cr\u00e8me br\u00fbl\u00e9e", "creme-brulee")
        self.assertSlug("\u00c5ngstr\u00f6m", "angstrom")
        self.assertSlug("na\u00efve caf\u00e9", "naive-cafe")
        self.assertSlug("\u00d1and\u00fa", "nandu")
        self.assertSlug("\u00e9", "e")

    def test_ascii_punctuation_separates_words(self):
        self.assertSlug("hello,world", "hello-world")
        self.assertSlug("foo/bar", "foo-bar")
        self.assertSlug("a&b", "a-b")
        self.assertSlug("a_b", "a-b")
        self.assertSlug("a.b", "a-b")
        self.assertSlug("well-known", "well-known")
        self.assertSlug("C++ rocks", "c-rocks")
        self.assertSlug("don\x27t", "don-t")

    def test_non_ascii_symbols_separate_words(self):
        self.assertSlug("hello \u4e16\u754c world", "hello-world")
        self.assertSlug("hi \U0001F642 there", "hi-there")
        self.assertSlug("a \u2014 b", "a-b")
        self.assertSlug("x \u20ac y", "x-y")

    def test_no_leading_or_trailing_hyphen(self):
        self.assertSlug("  hello  ", "hello")
        self.assertSlug("--hello--", "hello")
        self.assertSlug("!!hi!! there!!", "hi-there")

    def test_default_max_length_is_40(self):
        self.assertEqual(slugify("a" * 100), "a" * 40)
        self.assertEqual(slugify("a" * 40), "a" * 40)
        self.assertEqual(slugify("a" * 39 + " b"), "a" * 39)
        self.assertEqual(slugify("abc " * 30), "-".join(["abc"] * 10))
        self.assertEqual(len(slugify("abc " * 30)), 39)

    def test_exact_fit_and_off_by_one(self):
        self.assertSlug("hello world", "hello-world", 11)
        self.assertSlug("hello world", "hello", 10)
        self.assertSlug("hello big world", "hello-big-world", 15)
        self.assertSlug("hello big world", "hello-big", 9)

    def test_cut_at_word_boundary(self):
        self.assertSlug("hello world", "hello", 7)
        self.assertSlug("hello world", "hello", 6)
        self.assertSlug("hello big world", "hello", 8)

    def test_stops_at_first_word_that_does_not_fit(self):
        self.assertSlug("hello extraordinarily a", "hello", 10)
        self.assertSlug("hello extraordinarily a", "hello", 7)
        self.assertSlug("ab cdefghijkl m", "ab", 6)
        self.assertSlug("x yyyyyyyyyy z", "x", 5)

    def test_long_first_word_cut_inside(self):
        self.assertSlug("supercalifragilistic", "super", 5)
        self.assertSlug("supercal extra", "super", 5)
        self.assertSlug("abcdefghij klm", "abcd", 4)
        self.assertSlug("abcdefghij", "abcdefghij", 10)
        self.assertSlug("abcdefghij", "a", 1)

    def test_untitled(self):
        self.assertEqual(slugify(""), "untitled")
        self.assertEqual(slugify("   "), "untitled")
        self.assertEqual(slugify("!!! ---"), "untitled")
        self.assertEqual(slugify("\u4e16\u754c"), "untitled")
        self.assertEqual(slugify("\U0001F642"), "untitled")
        self.assertEqual(slugify("", 8), "untitled")
        self.assertEqual(slugify("!!!", 20), "untitled")
        self.assertLessEqual(len(slugify("!!!", 3)), 3)

    def test_max_length_below_one_raises(self):
        for bad in (0, -1, -40):
            with self.assertRaises(ValueError):
                slugify("hello world", bad)
        with self.assertRaises(ValueError):
            slugify("", 0)

    def test_max_length_one_is_valid(self):
        self.assertEqual(slugify("hello world", 1), "h")
        self.assertEqual(slugify("a b", 1), "a")

    def test_output_invariants_for_all_lengths(self):
        samples = [
            "Hello, World!",
            "  --a--b--  ",
            "Cr\u00e8me br\u00fbl\u00e9e 2.0",
            "x" * 75,
            "one two three four five six seven eight nine ten eleven twelve",
            "!!!",
            "a\u00e9 b\u00fc c",
        ]
        for text in samples:
            for n in range(1, 45):
                out = slugify(text, n)
                self.assertLessEqual(len(out), n, repr((text, n)))
                self.assertRegex(out, VALID, repr((text, n)))


if __name__ == "__main__":
    unittest.main()
