"""Fifty independent maintenance tickets, ten per language. No solutions in client workspaces."""
from dataclasses import dataclass
import json


@dataclass(frozen=True)
class Ticket:
    language: str
    name: str
    request: str
    broken: str
    fixed: str
    examples: tuple  # input, expected core result
    before: str = "@"
    after: str = "@"
    public: tuple = ()  # when a second edit is required

    @property
    def prompt(self):
        return (f"Fix {self.name} in this {self.language} project. {self.request} "
                "Preserve existing signatures and unrelated behavior. Edit the necessary source files "
                "in place. Do not run tests or add files. Stop after editing.")

    @property
    def ext(self):
        return {"Python": "py", "JavaScript": "mjs", "TypeScript": "ts", "Go": "go", "Rust": "rs"}[self.language]


def group(language):
    return lambda *args: Ticket(language, *args)


p, j, t, g, r = map(group, ("Python", "JavaScript", "TypeScript", "Go", "Rust"))
CASES = [
    p("slug", "Normalize whitespace runs to a single hyphen, trim and lowercase. Preserve punctuation.",
      "x.lower().replace(' ', '-')", "'-'.join(x.lower().split())",
      (("  A   B ", "a-b"), ("Hello\tWorld!", "hello-world!"), ("", ""), ("X-y", "x-y"))),
    p("suffix", "Get the final file extension without a dot, lowercase. Ignore directories and lone leading dots on hidden files.",
      "x.split('.')[-1]", "x.rsplit('/',1)[-1].rpartition('.')[2].lower() if '.' in x.rsplit('/',1)[-1][1:] else ''",
      ((".env", ""), ("a.tar.GZ", "gz"), ("a.b/c", ""), ("file", ""), (".a.js", "js"))),
    p("initials", "Use uppercase first letters of at most three whitespace-separated words, allowing empty input.",
      "x[:3]", "''.join(w[0].upper() for w in x.split()[:3])",
      (("ada lovelace", "AL"), (" a  b c d", "ABC"), ("", ""), ("Éva", "É"))),
    p("unique", "Remove repeated characters in first-seen order, case sensitive, retaining spaces.",
      "''.join(sorted(set(x)))", "''.join(dict.fromkeys(x))",
      (("banana", "ban"), ("AaA", "Aa"), ("", ""), ("a b a", "a b"))),
    p("pages", "Return pages of size 25 for a row count, rounding up. Zero and negative counts need no pages.",
      "x // 25", "max(0, (x+24)//25)", ((0, 0), (1, 1), (25, 1), (26, 2), (-2, 0), (101, 5))),
    p("week_start", "Return the Monday day-index on or before x. Index 0 is Monday. Handle negative days.",
      "x - x % 5", "x - x % 7", ((0, 0), (6, 0), (7, 7), (-2, -7), (19, 14))),
    p("currency", "The core rounds nonnegative cents to whole dollars, half up. The public API returns those rounded dollars in cents.",
      "x // 100", "(x+50)//100", ((49, 0), (50, 1), (150, 2), (999, 10)),
      "@", "@ * 100", (0, 100, 200, 1000)),
    p("handle", "The core trims whitespace, strips all leading @ signs and lowercases. The public API prefixes one @, except for empty results.",
      "x.lower()", "x.strip().lstrip('@').lower()", ((" @Bob ", "bob"), ("@@A", "a"), (" ", ""), ("Ab", "ab")),
      "@", "chr(64) + @ if @ else ''", ("@bob", "@a", "", "@ab")),
    p("retry", "Core returns exponential delay in seconds, 2 to the power of attempt x clamped to 0..6. Public API returns milliseconds.",
      "x*2", "2 ** max(0, min(x, 6))", ((-1, 1), (0, 1), (3, 8), (10, 64)),
      "@", "@ * 1000", (1000, 1000, 8000, 64000)),
    p("tag", "Core strips surrounding whitespace and lowercases. Public API wraps the result in square brackets, even when empty.",
      "x.strip()", "x.strip().lower()", ((" Hi ", "hi"), ("", ""), (" Ab C", "ab c")),
      "'<' + @ + '>'", "'[' + @ + ']'", ("[hi]", "[]", "[ab c]")),
    j("basename", "Remove trailing slashes and return the last path segment, treating both slash styles as separators.",
      "x.split('/').pop()", r"x.split(/[\\/]/).filter(Boolean).pop() || ''",
      (("/a/b/", "b"), ("a\\b", "b"), ("///", ""), ("a.txt", "a.txt"))),
    j("stripQuery", "Remove everything from the first ? or # onward without decoding the remaining URL.",
      "x.split('?')[0]", "x.split(/[?#]/)[0]",
      (("a#frag", "a"), ("a#b?c", "a"), ("abc", "abc"), ("a%23b?x", "a%23b"))),
    j("mask", "Mask all but the last four characters with *, leave shorter strings unchanged.",
      "x.slice(-4)", "x.slice(-4).padStart(x.length, '*')", (("12345", "*2345"), ("123", "123"), ("abcdef", "**cdef"), ("", ""))),
    j("reverse", "Reverse Unicode code points without breaking emoji surrogate pairs.",
      "x.split('').reverse().join('')", "Array.from(x).reverse().join('')", (("abc", "cba"), ("🚀a", "a🚀"), ("", ""), ("a💡b", "b💡a"))),
    j("timezone", "Wrap any integer hour into 0 through 23, including negative offsets.",
      "x % 24", "((x%24)+24)%24", ((-25, 23), (24, 0), (1, 1), (-1, 23), (50, 2))),
    j("medianPair", "For x representing the sum of two integers return their average rounded toward zero.",
      "Math.floor(x/2)", "Math.trunc(x/2)", ((-5, -2), (2, 1), (7, 3), (-8, -4))),
    j("route", "Core removes all leading and trailing slashes, preserving internal ones. The public API adds exactly one leading slash.",
      "x.trim()", r"x.replace(/^\/+|\/+$/g, '')", (("//a/b/", "a/b"), ("/", ""), ("x", "x")),
      "@", "'/' + @", ("/a/b", "/", "/x")),
    j("discount", "Core returns 15 percent of nonnegative cents rounded down. Public API returns the net price after subtracting the discount.",
      "x * 0.1", "Math.floor(x*15/100)", ((100, 15), (101, 15), (1, 0), (200, 30)),
      "@", "x - @", (85, 86, 1, 170)),
    j("ticket", "Core left-pads the supplied string with zeros to width four without truncation. Public API adds prefix T-.",
      "x.padEnd(3, '0')", "x.padStart(4,'0')", (("9", "0009"), ("12345", "12345"), ("", "0000")),
      "@", "'T-' + @", ("T-0009", "T-12345", "T-0000")),
    j("blocks", "Core rounds nonnegative bytes up to 1024-byte blocks. Public API returns the number of padding bytes.",
      "Math.floor(x/1024)", "Math.ceil(x/1024)", ((0, 0), (2, 1), (1024, 1), (1025, 2)),
      "@", "@ * 1024 - x", (0, 1022, 0, 1023)),
    t("port", "Accept integer ports 1 through 65535. Fall back to 443 for other values.",
      "x || 80", "Number.isInteger(x) && x>0 && x<=65535 ? x : 443",
      ((0, 443), (1, 1), (65535, 65535), (65536, 443), (-12, 443), (1.5, 443))),
    t("attribute", "Escape all ampersands, less-than signs and double quotes as &amp; &lt; and &quot; respectively, without double escaping generated entities.",
      "x.replace('&', '&amp;')", """x.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;')""",
      (('a&<"', "a&amp;&lt;&quot;"), ("&&", "&amp;&amp;"), ("ok", "ok"))),
    t("compact", "Remove ASCII spaces and tabs everywhere while keeping newlines.",
      "x.trim()", r"x.replace(/[ \t]/g, '')", ((" a b\tc", "abc"), ("\nx \n", "\nx\n"), ("", ""))),
    t("snake", "Convert lower camel case to lower snake case by inserting underscores before capitals following a lowercase letter or digit.",
      "x.toLowerCase()", "x.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase()",
      (("myId", "my_id"), ("a2Bee", "a2_bee"), ("oneTwoThree", "one_two_three"), ("item", "item"))),
    t("duration", "Round milliseconds to the nearest whole second, ties away from zero, including negative offsets.",
      "Math.round(x / 1000)", "Math.sign(x)*Math.round(Math.abs(x)/1000)",
      ((1500, 2), (-1500, -2), (499, 0), (-501, -1), (500, 1))),
    t("power", "Return the smallest power of two at least x, with a minimum result of 1.",
      "x * 2", "2 ** Math.ceil(Math.log2(Math.max(1,x)))", ((-1, 1), (0, 1), (3, 4), (16, 16), (17, 32))),
    t("opacity", "Core clamps x to 0..1. Public API returns the closest whole percentage, ties upward.",
      "Math.min(1,x)", "Math.min(1,Math.max(0,x))", ((-1, 0), (0.375, 0.375), (2, 1), (1, 1)),
      "@", "Math.round(@*100)", (0, 38, 100, 100)),
    t("language", "Core normalizes locale separators from underscores to hyphens and lowercases. Public API returns only the primary language.",
      "x.trim()", "x.replaceAll('_','-').toLowerCase()", (("EN_us", "en-us"), ("ZH_Hant_TW", "zh-hant-tw"), ("fr", "fr")),
      "@", "@.split('-')[0]", ("en", "zh", "fr")),
    t("minutes", "Core converts nonnegative seconds to complete minutes. Public API returns seconds left after those minutes.",
      "Math.ceil(x/60)", "Math.floor(x/60)", ((0, 0), (59, 0), (61, 1), (120, 2)),
      "@", "x - @ * 60", (0, 59, 1, 0)),
    t("header", "Core lowercases and trims a header name. Public API appends a colon and one space.",
      "x.trim()", "x.trim().toLowerCase()", ((" X-ID ", "x-id"), ("HOST", "host"), ("ok", "ok")),
      "@", "@ + ': '", ("x-id: ", "host: ", "ok: ")),
    g("Abs", "Return the magnitude of a signed integer.", "return x", "if x < 0 { return -x }; return x",
      ((-12, 12), (0, 0), (4, 4), (-1, 1))),
    g("Buckets", "Count 8-item buckets needed for a nonnegative count, rounding up.",
      "return x / 8", "return (x+7)/8", ((0, 0), (1, 1), (8, 1), (19, 3))),
    g("Sign", "Return -1 for negatives, 0 for zero and 1 for positives.",
      "if x > 0 { return 1 }; return 0", "if x < 0 { return -1 }; if x > 0 { return 1 }; return 0",
      ((0, 0), (-11, -1), (2, 1), (-1, -1))),
    g("Digits", "Count decimal digits in a signed integer, ignoring the sign. Zero has one digit.",
      "return 1", "n := 1; for x >= 10 || x <= -10 { x /= 10; n++ }; return n",
      ((0, 1), (-124, 3), (9, 1), (1000, 4), (47, 2))),
    g("Leap", "Return 1 for Gregorian leap years and 0 otherwise, including century exceptions.",
      "if x%4 == 0 { return 1 }; return 0", "if x%400 == 0 || (x%4 == 0 && x%100 != 0) { return 1 }; return 0",
      ((1900, 0), (2000, 1), (2024, 1), (2025, 0))),
    g("FloorTen", "Round signed integers down to the nearest multiple of ten.",
      "return x / 10 * 10", "if x<0 && x%10 != 0 { x -= 10 }; return x/10*10",
      ((-1, -10), (-20, -20), (11, 10), (0, 0))),
    g("Seats", "Core returns full tables of six for nonnegative attendees. API returns unseated attendees.",
      "return x/5", "return x/6", ((0, 0), (5, 0), (6, 1), (20, 3)), "@", "x - @*6", (0, 5, 0, 2)),
    g("Tax", "Core returns 8 percent tax on nonnegative cents, rounded up. API returns price plus tax.",
      "return x*8/100", "return (x*8+99)/100", ((0, 0), (1, 1), (100, 8), (101, 9)), "@", "x + @", (0, 2, 108, 110)),
    g("Stock", "Core clamps inventory to 0 through 50. API returns remaining space in a 50-unit warehouse.",
      "return x", "return min(50,max(0,x))", ((-1, 0), (12, 12), (99, 50)), "@", "50 - @", (50, 38, 0)),
    g("Quarter", "For month 1..12 core returns a one-based calendar quarter. API returns the first month in that quarter.",
      "return x/3", "return (x+2)/3", ((1, 1), (3, 1), (4, 2), (12, 4)), "@", "(@-1)*3 + 1", (1, 1, 4, 10)),
    r("wrap", "Normalize a signed angle in degrees to the interval 0 through 359.",
      "x % 360", "x.rem_euclid(360)", ((-1, 359), (361, 1), (0, 0), (-725, 355))),
    r("limit", "Clamp audio samples to the signed 16-bit range without wrapping.",
      "x as i16 as i32", "x.clamp(-32768,32767)", ((32768, 32767), (-45000, -32768), (12, 12), (0, 0))),
    r("next_id", "Increment the counter, saturating at the i32 maximum.",
      "x.wrapping_add(1)", "x.saturating_add(1)", ((0, 1), (2147483647, 2147483647), (-1, 0))),
    r("bits", "Count the set bits in the full 32-bit representation, including negative values.",
      "x & 1", "x.count_ones() as i32", ((0, 0), (7, 3), (-1, 32), (16, 1))),
    r("temperature", "Convert Celsius to Fahrenheit using integer arithmetic, truncating the scaled term toward zero before adding 32.",
      "x / 5 * 9 + 32", "x * 9 / 5 + 32", ((0, 32), (2, 35), (-3, 27), (100, 212))),
    r("triangle", "Sum integers from 1 through x inclusive, returning zero for nonpositive inputs.",
      "x * (x-1) / 2", "if x<=0 {0} else {x*(x+1)/2}", ((0, 0), (-3, 0), (1, 1), (10, 55))),
    r("alignment", "Core rounds a nonnegative offset up to a multiple of 16. API returns padding needed to reach the alignment.",
      "x / 16 * 16", "(x+15)/16*16", ((0, 0), (1, 16), (16, 16), (20, 32)), "@", "@ - x", (0, 15, 0, 12)),
    r("octet", "Core extracts the low byte as an unsigned value. API returns the complementary byte.",
      "x % 256", "x & 255", ((-1, 255), (256, 0), (511, 255), (2, 2)), "@", "255 - @", (0, 255, 0, 253)),
    r("epoch", "Core converts signed Unix seconds into whole days rounded toward negative infinity. API returns seconds since start of that day.",
      "x/86400", "x.div_euclid(86400)", ((-1, -1), (0, 0), (90000, 1)), "@", "x - @ * 86400", (86399, 0, 3600)),
    r("battery", "Core clamps a percentage to 0..100. API returns the count of fully lit segments on a 5-segment indicator.",
      "x.min(100)", "x.clamp(0,100)", ((-2, 0), (19, 19), (20, 20), (130, 100)), "@", "@ / 20", (0, 0, 1, 5)),
]


def function(case, api, fixed):
    name, ext = case.name, case.ext
    value = case.fixed if fixed else case.broken
    if api:
        fn = {"go": "core", "rs": "crate::core::"}.get(ext, "core.")
        value = (case.after if fixed else case.before).replace("@", fn + name + "(x)")
        if ext == "go":
            value = "return " + value
    if ext == "py":
        return f"def {name}(x):\n    return {value}\n"
    if ext == "go":
        return f"func {'' if api else 'core'}{name}(x int) int {{ {value} }}\n"
    if ext == "rs":
        return f"pub fn {name}(x: i32) -> i32 {{ {value} }}\n"
    kind = "string" if isinstance(case.examples[0][0], str) else "number"
    hint = ": " + kind if ext == "ts" else ""
    return f"export function {name}(x{hint}){hint} {{ return {value}; }}\n"


def project(case, fixed=False, *, cohort=None):
    ext = case.ext
    others = [c for c in (cohort or CASES) if c.ext == ext]
    result = {}
    for api, stem in enumerate(("core", "api")):
        header = {"py": "import core\n", "mjs": "import * as core from './core.mjs';\n",
                  "ts": "import * as core from './core.ts';\n"}.get(ext, "") if api else ""
        if ext == "go":
            header = "package main\n"
        result[f"{stem}.{ext}"] = header + "\n".join(function(c, api, c is case and fixed) for c in others)
    return result


def grader(case):
    lang, name = case.ext, case.name
    js = lang in ("mjs", "ts")
    text = {"py": "import api, core\n", "go": "package main\nfunc main() {\n",
            "rs": "mod api; mod core; fn main() {\n"}.get(lang, "")
    if js:
        text = "".join(f"import * as {m} from './{m}.{lang}';\n" for m in ("api", "core"))
    for i, (arg, expected) in enumerate(case.examples):
        for mod, answer in (("core", expected), ("api", case.public[i] if case.public else expected)):
            prefix = {"go": "core" if mod == "core" else "", "rs": mod + "::"}.get(lang, mod + ".")
            call = f"{prefix}{name}({json.dumps(arg, ensure_ascii=False)})"
            v = json.dumps(answer, ensure_ascii=False)
            if js:
                text += f"if ({call} !== {v}) throw Error('mismatch');\n"
            elif lang == "py":
                text += f"assert {call} == {v}\n"
            elif lang == "go":
                text += f'if {call} != {v} {{ panic("mismatch") }}\n'
            else:
                text += f"assert_eq!({call}, {v});\n"
    return text + ("}\n" if lang in ("go", "rs") else "")
