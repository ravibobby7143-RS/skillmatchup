import random
import unittest

from slugify import slugify


ALLOWED = set("abcdefghijklmnopqrstuvwxyz0123456789-")


def rep(c, n):
    return c.ljust(n, c)


def oracle_words(text):
    words = []
    cur = ""
    for ch in text.lower():
        if ("a" <= ch <= "z") or ("0" <= ch <= "9"):
            cur = cur + ch
        else:
            if cur:
                words.append(cur)
            cur = ""
    if cur:
        words.append(cur)
    return words


def oracle(text, max_length=40):
    if max_length < 1:
        raise ValueError("max_length must be at least 1")
    words = oracle_words(text)
    if not words:
        return "untitled"[:max_length]
    out = words[0][:max_length]
    for w in words[1:]:
        if len(out) + 1 + len(w) > max_length:
            break
        out = out + "-" + w
    return out


class TestCharacters(unittest.TestCase):
    def test_lowercases(self):
        self.assertEqual(slugify("Hello World"), "hello-world")
        self.assertEqual(slugify("HELLO"), "hello")

    def test_digits_kept(self):
        self.assertEqual(slugify("Top 10 Tips 2026"), "top-10-tips-2026")
        self.assertEqual(slugify("2026"), "2026")
        self.assertEqual(slugify("123"), "123")

    def test_output_charset(self):
        for text in ["Crème brûlée!!", "  --Hello__World--  ", "a.b/c+d", "2026 ÉCOLE", "x" + chr(9) + "y", "Ångström"]:
            out = slugify(text)
            self.assertTrue(set(out) <= ALLOWED, msg=repr((text, out)))


class TestSeparators(unittest.TestCase):
    def test_punctuation_and_space_separate(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")
        self.assertEqual(slugify("a_b"), "a-b")
        self.assertEqual(slugify("a.b"), "a-b")
        self.assertEqual(slugify("a/b"), "a-b")
        self.assertEqual(slugify("a+b=c"), "a-b-c")
        self.assertEqual(slugify("x" + chr(9) + "y"), "x-y")
        self.assertEqual(slugify("x" + chr(10) + "y"), "x-y")

    def test_existing_hyphen_separates(self):
        self.assertEqual(slugify("well-known"), "well-known")
        self.assertEqual(slugify("a--b"), "a-b")

    def test_apostrophe_separates(self):
        self.assertEqual(slugify("don" + chr(39) + "t"), "don-t")

    def test_runs_collapse_to_single_hyphen(self):
        self.assertEqual(slugify("a   b"), "a-b")
        self.assertEqual(slugify("a - b"), "a-b")
        self.assertEqual(slugify("a---b"), "a-b")
        self.assertEqual(slugify("a_ _b"), "a-b")


class TestAccents(unittest.TestCase):
    def test_accents_stripped(self):
        self.assertEqual(slugify("Crème brûlée"), "creme-brulee")
        self.assertEqual(slugify("Ångström"), "angstrom")
        self.assertEqual(slugify("naïve café"), "naive-cafe")
        self.assertEqual(slugify("Müller"), "muller")
        self.assertEqual(slugify("ÉCOLE"), "ecole")

    def test_accent_does_not_split_word(self):
        self.assertEqual(slugify("Crème"), "creme")


class TestNoEdgeHyphens(unittest.TestCase):
    def test_leading_and_trailing_stripped(self):
        self.assertEqual(slugify("  hello  "), "hello")
        self.assertEqual(slugify("--hello--"), "hello")
        self.assertEqual(slugify("!!!hello???"), "hello")
        self.assertEqual(slugify("hello!"), "hello")

    def test_no_hyphen_after_word_cut(self):
        self.assertEqual(slugify("alpha beta", 6), "alpha")
        self.assertEqual(slugify("alpha beta", 9), "alpha")
        self.assertEqual(slugify("alpha-beta", 9), "alpha")
        self.assertEqual(slugify("ab cd", 3), "ab")
        self.assertEqual(slugify("abc-def", 3), "abc")
        self.assertEqual(slugify("ab cdefgh", 4), "ab")
        self.assertEqual(slugify("abc de", 4), "abc")


class TestDefaultLength(unittest.TestCase):
    def test_default_is_40(self):
        self.assertEqual(slugify(rep("a", 40)), rep("a", 40))
        self.assertEqual(slugify(rep("a", 41)), rep("a", 40))
        self.assertEqual(slugify(rep("a", 200)), rep("a", 40))

    def test_explicit_length_used(self):
        self.assertEqual(slugify(rep("a", 50), 50), rep("a", 50))
        self.assertEqual(slugify(rep("a", 50), 30), rep("a", 30))
        self.assertEqual(slugify(rep("a", 50), max_length=30), rep("a", 30))

    def test_default_word_boundary(self):
        self.assertEqual(slugify("word word word word word word word word word word"), "word-word-word-word-word-word-word-word")
        self.assertEqual(slugify("The quick brown fox, jumps over: the lazy dog 2026!"), "the-quick-brown-fox-jumps-over-the-lazy")


class TestWordBoundaryCut(unittest.TestCase):
    def test_whole_words_while_they_fit(self):
        self.assertEqual(slugify("alpha beta gamma", 10), "alpha-beta")
        self.assertEqual(slugify("alpha beta", 10), "alpha-beta")
        self.assertEqual(slugify("aa bbb c dddd", 6), "aa-bbb")

    def test_stop_at_first_word_that_does_not_fit(self):
        self.assertEqual(slugify("ab abcdefghijk c", 5), "ab")
        self.assertEqual(slugify("ab abcdefghijk c", 4), "ab")
        self.assertEqual(slugify("ab abcdefghijk c", 40), "ab-abcdefghijk-c")


class TestInsideWordCut(unittest.TestCase):
    def test_cut_inside_first_word(self):
        self.assertEqual(slugify("abcdefghij klm", 4), "abcd")
        self.assertEqual(slugify("abcdefghij", 4), "abcd")
        self.assertEqual(slugify("abcdefghij", 1), "a")

    def test_first_word_exact_fit(self):
        self.assertEqual(slugify("abcd efg", 4), "abcd")
        self.assertEqual(slugify("abcdefghij klm", 10), "abcdefghij")

    def test_second_word_not_cut_inside(self):
        self.assertEqual(slugify("abcdefghi jk", 10), "abcdefghi")
        self.assertEqual(slugify("abcdefghi jk", 12), "abcdefghi-jk")


class TestUntitled(unittest.TestCase):
    def test_no_letters_or_digits(self):
        self.assertEqual(slugify(""), "untitled")
        self.assertEqual(slugify("   "), "untitled")
        self.assertEqual(slugify("!!!"), "untitled")
        self.assertEqual(slugify("-_-.~"), "untitled")
        self.assertEqual(slugify("@#~"), "untitled")

    def test_untitled_respects_max_length(self):
        for m in range(1, 8):
            out = slugify("", m)
            self.assertLessEqual(len(out), m)
            self.assertTrue("untitled".startswith(out))
        self.assertEqual(slugify("", 8), "untitled")

    def test_not_untitled_when_content_present(self):
        self.assertNotEqual(slugify("Crème"), "untitled")


class TestMaxLengthValidation(unittest.TestCase):
    def test_zero_and_negative_raise(self):
        with self.assertRaises(ValueError):
            slugify("hello", 0)
        with self.assertRaises(ValueError):
            slugify("hello", -1)
        with self.assertRaises(ValueError):
            slugify("", 0)
        with self.assertRaises(ValueError):
            slugify("!!!", 0)
        with self.assertRaises(ValueError):
            slugify("hello", max_length=0)

    def test_one_is_allowed(self):
        self.assertEqual(slugify("hello world", 1), "h")
        self.assertEqual(slugify("hello", max_length=1), "h")

    def test_returns_str(self):
        self.assertIsInstance(slugify("Crème"), str)


class TestLimitsForEveryLength(unittest.TestCase):
    def test_every_max_length_respects_rules(self):
        text = "The quick brown fox, jumps over: the lazy dog 2026!"
        for m in range(1, 60):
            out = slugify(text, m)
            self.assertLessEqual(len(out), m, msg=m)
            self.assertTrue(set(out) <= ALLOWED, msg=(m, out))
            self.assertFalse(out.startswith("-"), msg=(m, out))
            self.assertFalse(out.endswith("-"), msg=(m, out))
            self.assertNotIn("--", out, msg=(m, out))


class TestAgainstReference(unittest.TestCase):
    def test_random_ascii_inputs_match_reference(self):
        rng = random.Random(12345)
        alphabet = "abcXYZ019 -_.,!?/" + chr(9)
        for _ in range(3000):
            length = rng.randint(0, 60)
            text = "".join(rng.choice(alphabet) for _ in range(length))
            m = rng.randint(1, 50)
            self.assertEqual(slugify(text, m), oracle(text, m), msg=repr((text, m)))
            self.assertEqual(slugify(text), oracle(text), msg=repr(text))


if __name__ == "__main__":
    unittest.main()
