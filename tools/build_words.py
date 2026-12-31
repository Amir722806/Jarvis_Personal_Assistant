"""Make app/core/words/urdu_words.tsv: Urdu words in Hindi letters and in Roman Urdu. JARVIS does not need this to run.

Run: python tools/build_words.py kaikki.org-dictionary-Urdu.jsonl
The input is the Urdu part of Wiktionary (CC BY-SA), from https://kaikki.org/dictionary/Urdu/
Wiktionary gives the exact sound of every word and all its forms ("kartā", "laṛkõ"). Fixed rules turn the sound into letters.
"""

import json
import re
import sys
import unicodedata
from pathlib import Path

GUESSED = 30  # Without a Hindi spelling to start from, a word is only used when there is nothing better.
OUT = Path(__file__).resolve().parents[1] / "app" / "core" / "words" / "urdu_words.tsv"
VOWELS = {"a": ("अ", ""), "ā": ("आ", "ा"), "i": ("इ", "ि"), "ī": ("ई", "ी"), "u": ("उ", "ु"), "ū": ("ऊ", "ू"),
          "e": ("ए", "े"), "o": ("ओ", "ो"), "ai": ("ऐ", "ै"), "au": ("औ", "ौ")}
CONSONANTS = {"kh": "ख", "gh": "घ", "ch": "छ", "jh": "झ", "ṭh": "ठ", "ḍh": "ढ", "ṛh": "ढ़", "th": "थ", "dh": "ध", "ph": "फ",
              "bh": "भ", "k": "क", "g": "ग", "c": "च", "j": "ज", "ṭ": "ट", "ḍ": "ड", "ṛ": "ड़", "t": "त", "d": "द", "n": "न",
              "p": "प", "f": "फ़", "b": "ब", "m": "म", "y": "य", "r": "र", "l": "ल", "v": "व", "ś": "श", "š": "श", "s": "स",
              "z": "ज़", "ž": "झ़", "x": "ख़", "ġ": "ग़", "q": "क़", "h": "ह"}
ROMAN = {"c": "ch", "ch": "chh", "ṭ": "t", "ṭh": "th", "ḍ": "d", "ḍh": "dh", "ṛ": "r", "ṛh": "rh", "ś": "sh", "š": "sh",
         "ž": "zh", "x": "kh", "ġ": "gh", "v": "w", "ai": "ai", "au": "au"}
SOUND = re.compile("|".join(sorted([*VOWELS, *CONSONANTS, "~"], key=len, reverse=True)))

# Common words that Wiktionary misses or has with a mistake: Urdu, Hindi, sound.
MISSING = """
رکھنا रखना rakhnā|پڑنا पड़ना paṛnā|رکنا रुकना ruknā|دہرانا दोहराना dohrānā|چھوڑنا छोड़ना choṛnā|بڑھنا बढ़ना baṛhnā|بڑھانا बढ़ाना baṛhānā
گھٹانا घटाना ghaṭānā|بچانا बचाना bacānā|بچنا बचना bacnā|سکھانا सिखाना sikhānā|دکھانا दिखाना dikhānā|دکھنا दिखना dikhnā|پڑھانا पढ़ाना paṛhānā
سمجھانا समझाना samjhānā|جوڑنا जोड़ना joṛnā|توڑنا तोड़ना toṛnā|ڈالنا डालना ḍālnā|نکالنا निकालना nikālnā|نکلنا निकलना nikalnā|روکنا रोकना roknā
بدلنا बदलना badalnā|ملانا मिलाना milānā|ملنا मिलना milnā|چننا चुनना cunnā|گننا गिनना ginnā|دبانا दबाना dabānā|کھولنا खोलना kholnā|کھلنا खुलना khulnā
لگنا लगना lagnā|لگانا लगाना lagānā|پہنچنا पहुँचना pahũcnā|پوچھنا पूछना pūchnā|سننا सुनना sunnā|سنانا सुनाना sunānā|ٹوٹنا टूटना ṭūṭnā|بیٹھنا बैठना baiṭhnā
اٹھنا उठना uṭhnā|اٹھانا उठाना uṭhānā|گھومنا घूमना ghūmnā|بھولنا भूलना bhūlnā|پکڑنا पकड़ना pakaṛnā|بھیجنا भेजना bhejnā|چلانا चलाना calānā|چلنا चलना calnā
سود सूद sūd|مرحلہ मरहला marhalā|جدول जदवल jadval|ردیف रदीफ़ radīf|متغیر मुतग़य्यर mutaġayyar|متغیرات मुतग़य्यरात mutaġayyarāt|حجم हजम hajam|یافتہ याफ़्ता yāftā
عدد अदद adad|پھر फिर phir|کام काम kām
"""
# The endings of every regular verb: Urdu, Hindi, sound. After a consonant (چل) and after a vowel (بنا).
SAME = "تا ता tā|تے ते te|تی ती tī|تیں तीं tī~|نا ना nā|نے ने ne|نی नी nī"
AFTER_CONSONANT = "ا ा ā|ے े e|ی ी ī|یں ें e~|و ो o|وں ूँ ū~|یے िए ie|ئیے िए ie|" + SAME
AFTER_VOWEL = "یا या yā|ئے ए e|ۓ ए e|ئی ई ī|ئیں एँ e~|ؤ ओ o|ؤں ऊँ ū~|ئیے इए ie|" + SAME


def verb_forms(word: str, letters: str, sound: list[str]):
    """All forms of a verb such as چلنا: چلتا, چلے, چلیں ..."""
    word, letters, sound = word[:-2], letters[:-2], sound[:-2]
    yield word, letters, sound
    if sound[-1] in ("e", "ī", "i", "u", "ū"):
        return  # These few change their beginning (lenā, liyā). They are in the word list by hand.
    for ending in (AFTER_VOWEL if sound[-1] in VOWELS else AFTER_CONSONANT).split("|"):
        urdu, hindi_, latin = ending.split()
        yield word + urdu, letters + hindi_, [*sound, *split_sound(latin)]


def noun_forms(word: str, letters: str, sound: list[str]):
    """The plurals of a noun: کام, کاموں and عدد, عددوں and لڑکا, لڑکوں."""
    if word[-1] in "اہ" and letters[-1] == "ा":
        yield word[:-1] + "ے", letters[:-1] + "े", [*sound[:-1], "e"]
        yield word[:-1] + "وں", letters[:-1] + "ों", [*sound[:-1], "o", "~"]
    elif word[-1] == "ی" and letters[-1] == "ी":
        yield word + "وں", letters[:-1] + "ियों", [*sound[:-1], "i", "y", "o", "~"]
        yield word + "اں", letters[:-1] + "ियाँ", [*sound[:-1], "i", "y", "ā", "~"]
    elif sound[-1] in CONSONANTS:
        yield word + "وں", letters + "ों", [*sound, "o", "~"]
        yield word + "یں", letters + "ें", [*sound, "e", "~"]


def tidy(sound: str) -> str:
    """One way of writing the sounds. A nose sound becomes "~" after its vowel."""
    sound = unicodedata.normalize("NFD", sound.lower())
    sound = re.sub("[\u0360\u0324'’ʾʿ-]", "", sound).replace("a\u0303i", "ai\u0303").replace("a\u0303u", "au\u0303")
    sound = re.sub("([aeiou]\u0304?)\u0303", r"\1~", sound).replace("m\u0310", "~")
    return unicodedata.normalize("NFC", sound)


def split_sound(sound: str) -> list[str] | None:
    """The sounds of a word one by one, or None when it holds a sign that is not known here."""
    parts = SOUND.findall(sound)
    return parts if "".join(parts) == sound else None


def hindi(parts: list[str], after_consonant: bool = False) -> str:
    """Sounds in Hindi letters. `after_consonant`: these sounds are added to a word that ends in a consonant."""
    text, open_, glued = "", after_consonant, after_consonant
    for number, part in enumerate(parts):
        if part in VOWELS:
            text += VOWELS[part][1 if open_ else 0]
            open_ = False
        elif part == "~":
            text += "ँ" if text[-1:] in "अआउऊाुू" or not text else "ं"
        else:
            # Two consonants together are joined, but not where an ending begins: कर + ता = करता.
            text += ("्" if open_ and not (number == 0 and glued) else "") + CONSONANTS[part]
            open_ = True
    return text


def roman(parts: list[str]) -> str:
    """Sounds as Pakistanis type them: long vowels are only doubled in short words (kaam, theek) and at the start (aaj)."""
    vowels = [part for part in parts if part in VOWELS]
    short = len(vowels) == 1 and parts[-1] not in VOWELS and parts[-1] != "~"
    text = ""
    for number, part in enumerate(parts):
        following = parts[number + 1] if number + 1 < len(parts) else ""
        if part == "~":
            text += "n"
        elif part == "ā":
            text += "aa" if short or number == 0 else "a"
        elif part == "ī":
            text += "ee" if following not in ("", "~") else "i"  # seekho, but jaldi
        elif part == "ū":
            text += "oo" if following not in ("", "~") else "u"
        elif part == "a" and following == "h" and number + 2 < len(parts) and parts[number + 2] not in VOWELS:
            text += "e"  # rehta, kehna
        elif part == "e" and following == "~":
            text += "ei"
        else:
            text += ROMAN.get(part, part)
    return text


def bare(word: str) -> str:
    """Without the small vowel signs that are normally not written."""
    return re.sub("[\u064b-\u0652\u0670\u0656-\u065f]", "", unicodedata.normalize("NFC", word)).replace("ۂ", "ہ")


def build(source: Path) -> dict[str, tuple[str, str]]:
    found: dict[str, tuple[int, str, str]] = {}

    def keep(rank: int, word: str, letters: str, sound: list[str]) -> None:
        word = bare(word)
        if word.endswith("یں") and (sound[-2:] == ["ī", "~"]) != word.endswith("تیں"):
            rank += 1  # "کریں" is karẽ, but "کرتیں" is kartī̃.
        if re.fullmatch("[\u0620-\u06d3]+", word) and letters and (word not in found or rank < found[word][0]):
            found[word] = (rank, letters, roman(sound))

    def keep_forms(rank: int, forms) -> None:
        for word, letters, sound in forms:
            keep(rank, word, letters, sound)

    for item in re.split(r"[|\n]", MISSING.strip()):
        word, letters, sound = item.split()
        sound = split_sound(tidy(sound))
        keep(-2, word, letters, sound)
        keep_forms(-1, verb_forms(word, letters, sound) if word.endswith("نا") else noun_forms(word, letters, sound))

    ranks = {"pron": 0, "postp": 0, "conj": 0, "verb": 1, "adv": 1, "num": 1, "det": 1, "adj": 2, "noun": 2, "particle": 1, "name": 5}
    for line in source.open(encoding="utf-8"):
        entry = json.loads(line)
        forms = entry.get("forms", [])
        rank = ranks.get(entry.get("pos"), 4)
        if entry.get("pos") in ("character", "suffix", "prefix", "phrase", "proverb"):
            continue
        sounds = [tidy(form["form"]) for form in forms if "romanization" in form.get("tags", [])]
        spelled = [form["form"] for form in forms if "Hindi" in form.get("tags", [])]
        lemma = split_sound(sounds[0]) if sounds else None
        letters = spelled[0] if spelled and re.fullmatch("[\u0900-\u097f]+", spelled[0]) else ""
        if lemma:
            keep(rank * 4 + (0 if letters else GUESSED), entry["word"], letters or hindi(lemma), lemma)
        if lemma and letters and re.fullmatch("[\u0620-\u06d3]+", bare(entry["word"])):
            if entry["pos"] == "verb" and letters.endswith("ना") and lemma[-2:] == ["n", "ā"] and len(lemma) > 3:
                keep_forms(rank * 4 + 1, verb_forms(bare(entry["word"]), letters, lemma))
            elif entry["pos"] == "noun":
                keep_forms(rank * 4 + 3, noun_forms(bare(entry["word"]), letters, lemma))
        # The beginning that all forms share: "kar" of "karnā", "laṛk" of "laṛkā". It keeps its normal Hindi spelling.
        stems = []
        if lemma and letters:
            stems.append((lemma, letters))
            if entry["pos"] == "verb" and lemma[-2:] == ["n", "ā"] and letters.endswith("ना"):
                stems.append((lemma[:-2], letters[:-2]))
            elif lemma[-1] in ("ā", "ī") and letters[-1] in "ाी":
                stems.append((lemma[:-1], letters[:-1]))
        for form in forms:
            words, spoken = form.get("form", "").split(), tidy(form.get("roman", "")).split()
            if not spoken or len(words) != len(spoken):
                continue
            for word, sound in zip(words, spoken):  # "کرتا ہوں" gives two words.
                parts = split_sound(sound)
                if not parts:
                    continue
                stem = next(((start, text) for start, text in stems if parts[:len(start)] == start), None)
                if stem:
                    rest, text = parts[len(stem[0]):], stem[1]
                    text += hindi(rest, after_consonant=stem[0][-1] not in VOWELS and stem[0][-1] != "~") if rest else ""
                else:
                    text = hindi(parts)
                keep(rank * 4 + (2 if stem else GUESSED), word, text, parts)
    return {word: (letters, latin) for word, (_, letters, latin) in found.items()}


if __name__ == "__main__":
    words = build(Path(sys.argv[1]))
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("".join(f"{word}\t{letters}\t{latin}\n" for word, (letters, latin) in sorted(words.items())), encoding="utf-8")
    print(f"{len(words)} words in {OUT}")
