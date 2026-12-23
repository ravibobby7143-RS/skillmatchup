import re
import unittest

from slugify import slugify


SLUG_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
APOSTROPHE = chr(39)


def rep(ch, n):
    return "".join(ch for _ in range(n))


ASCII_TEXTS = [
    "The quick brown fox jumps over the lazy dog",
    "a bb ccc dddd eeeee",
    "Version 2.0 release candidate",
    "  Hello   World -- foo_bar 42  ",
    rep("x", 70),
    "abc123 X9y and more words here",
]
MIXED_TEXTS = ASCII_TEXTS + [
    "Crème brûlée, 2024!",
    "!!!",
    "",
]


def expected_words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


class FormatTests(unittest.TestCase):
    def test_lowercases(self):
        self.assertEqual(slugify("HELLO World"), "hello-world")

    def test_words_joined_by_single_hyphen(self):
        self.assertEqual(slugify("one two three"), "one-two-three")

    def test_separator_runs_collapse_to_one_hyphen(self):
        self.assertEqual(slugify("a   --  b"), "a-b")

    def test_punctuation_separates_words(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")
        self.assertEqual(slugify("a.b/c_d"), "a-b-c-d")
        self.assertEqual(slugify("don" + APOSTROPHE + "t"), "don-t")

    def test_whitespace_kinds_separate_words(self):
        self.assertEqual(slugify("a\tb\nc\rd"), "a-b-c-d")

    def test_digits_kept(self):
        self.assertEqual(slugify("Version 2.0"), "version-2-0")
        self.assertEqual(slugify("123"), "123")
        self.assertEqual(slugify("0"), "0")

    def test_letters_and_digits_inside_word(self):
        self.assertEqual(slugify("abc123 X9y"), "abc123-x9y")

    def test_no_leading_hyphen(self):
        self.assertEqual(slugify("  leading"), "leading")
        self.assertEqual(slugify("--leading"), "leading")

    def test_no_trailing_hyphen(self):
        self.assertEqual(slugify("trailing  "), "trailing")
        self.assertEqual(slugify("trailing--"), "trailing")


class AccentTests(unittest.TestCase):
    def test_accents_stripped(self):
        self.assertEqual(slugify("Crème"), "creme")
        self.assertEqual(slugify("Crème brûlée"), "creme-brulee")
        self.assertEqual(slugify("Ångström"), "angstrom")
        self.assertEqual(slugify("é"), "e")

    def test_accent_does_not_split_word(self):
        self.assertEqual(slugify("naïve"), "naive")


class LengthTests(unittest.TestCase):
    def test_default_limit_is_40(self):
        self.assertEqual(slugify(rep("a", 20) + " " + rep("b", 19)), rep("a", 20) + "-" + rep("b", 19))
        self.assertEqual(slugify(rep("a", 20) + " " + rep("b", 20)), rep("a", 20))
        self.assertEqual(len(slugify(rep("x", 100))), 40)

    def test_long_first_word_cut_inside_by_default(self):
        self.assertEqual(slugify(rep("a", 50)), rep("a", 40))

    def test_exact_fit_kept(self):
        self.assertEqual(slugify("abc def", max_length=7), "abc-def")
        self.assertEqual(slugify("abcdefghij", max_length=10), "abcdefghij")

    def test_cut_at_word_boundary(self):
        self.assertEqual(slugify("abc def", max_length=6), "abc")
        self.assertEqual(slugify("a b c d e", max_length=8), "a-b-c-d")

    def test_first_word_cut_inside_when_too_long(self):
        self.assertEqual(slugify("abcdefghij", max_length=4), "abcd")
        self.assertEqual(slugify("abcdefghij klm", max_length=4), "abcd")

    def test_no_hyphen_left_after_cut(self):
        self.assertEqual(slugify("abc defgh", max_length=4), "abc")
        self.assertEqual(slugify("abc defgh", max_length=5), "abc")

    def test_stops_at_first_word_that_does_not_fit(self):
        self.assertEqual(slugify("aaaa bbbbbbb c", max_length=6), "aaaa")
        self.assertEqual(slugify("a bb ccccccc d", max_length=5), "a-bb")


class UntitledTests(unittest.TestCase):
    def test_no_letters_or_digits_gives_untitled(self):
        for text in ["", "   ", "!!!", "---", "-_-", "?!."]:
            self.assertEqual(slugify(text), "untitled", text)

    def test_untitled_respects_max_length(self):
        out = slugify("!!!", max_length=3)
        self.assertLessEqual(len(out), 3)
        self.assertTrue("untitled".startswith(out))


class MaxLengthErrorTests(unittest.TestCase):
    def test_zero_raises(self):
        with self.assertRaises(ValueError):
            slugify("hello", max_length=0)

    def test_negative_raises(self):
        with self.assertRaises(ValueError):
            slugify("hello", max_length=-5)

    def test_empty_text_still_raises(self):
        with self.assertRaises(ValueError):
            slugify("", max_length=0)

    def test_one_is_allowed(self):
        self.assertEqual(slugify("hello world", max_length=1), "h")


class PropertyTests(unittest.TestCase):
    def test_format_and_length_for_all_limits(self):
        for text in MIXED_TEXTS:
            for n in range(1, 60):
                out = slugify(text, max_length=n)
                self.assertLessEqual(len(out), n, (text, n))
                self.assertTrue(SLUG_RE.fullmatch(out), (text, n, out))

    def test_word_boundary_rule_for_all_limits(self):
        for text in ASCII_TEXTS:
            words = expected_words(text)
            for n in range(1, 60):
                out = slugify(text, max_length=n)
                if len(words[0]) not in range(n + 1):
                    self.assertEqual(out, words[0][:n], (text, n))
                else:
                    k = 1
                    while len(words[: k + 1]) == k + 1 and len("-".join(words[: k + 1])) in range(n + 1):
                        k += 1
                    self.assertEqual(out, "-".join(words[:k]), (text, n))


if __name__ == "__main__":
    unittest.main()
