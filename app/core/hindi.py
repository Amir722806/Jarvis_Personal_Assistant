"""Writes an Urdu script in Hindi letters for the Hindi voice, and in Roman Urdu for the screen.

Spoken Hindi and Urdu are the same language for everyday words, only the letters differ. So nothing is translated:
every word stays the same word, one for one. The Hindi voice leaves out most words in Urdu letters.
"""

import functools
import re
import unicodedata
from pathlib import Path

LIST = Path(__file__).with_name("words") / "urdu_words.tsv"  # From Wiktionary, made by tools/build_words.py.
URDU = "\u0610-\u061a\u0620-\u065f\u0670-\u06d3\u06d5-\u06ed"
URDU_WORD = re.compile(f"[{URDU}]+")
SIGNS = str.maketrans({"؟": "?", "،": ",", "۔": ".", "؛": ";"})
HINDI_SIGNS = str.maketrans({"؟": "?", "،": ",", "۔": "।", "؛": ";"})

# These win over the word list: Urdu = Hindi letters = Roman. English words stay English, both voices know them.
WORDS = """
میں = में = mein | ہے = है = hai | ہیں = हैं = hain | ہوں = हूँ = hoon | ہو = हो = ho | یہ = ये = ye | وہ = वो = wo
اس = इस = is | ان = इन = in | اسے = इसे = ise | انہیں = इन्हें = inhein | انھیں = इन्हें = inhein | اسی = इसी = isi | کہ = कि = ke | نہ = न = na
کیا = क्या = kya | کو = को = ko | کا = का = ka | کی = की = ki | کے = के = ke | سے = से = se | نے = ने = ne | پر = पर = par
تک = तक = tak | اور = और = aur | تو = तो = to | بھی = भी = bhi | ہی = ही = hi | آپ = आप = aap | ہم = हम = hum | اب = अब = ab
جو = जो = jo | جس = जिस = jis | جب = जब = jab | تب = तब = tab | اگر = अगर = agar | مگر = मगर = magar | لیکن = लेकिन = lekin
کر = कर = kar | کرکے = करके = karke | گا = गा = ga | گی = गी = gi | گے = गे = ge | ہوگا = होगा = hoga | ہوگی = होगी = hogi | ہونگے = होंगे = honge
ہوا = हुआ = hua | ہوئے = हुए = hue | ہوئی = हुई = hui | ہوتا = होता = hota | ہوتی = होती = hoti | ہوتے = होते = hote
گیا = गया = gaya | گئی = गई = gayi | گئے = गए = gaye | گئیں = गईं = gayin | لیے = लिए = liye | لئے = लिए = liye | دیا = दिया = diya | لیا = लिया = liya
جائے = जाए = jaye | جاۓ = जाए = jaye | جائیں = जाएँ = jayein | جاؤ = जाओ = jao | آئے = आए = aaye | آئیں = आएँ = aayein | آ = आ = aa
بنائیں = बनाएँ = banayein | دکھائیں = दिखाएँ = dikhayein | لگائیں = लगाएँ = lagayein | بتائیں = बताएँ = batayein | چلائیں = चलाएँ = chalayein
نہیں = नहीं = nahi | ہاں = हाँ = haan | کیوں = क्यों = kyun | کیونکہ = क्योंकि = kyunke | کیسے = कैसे = kaise | کہاں = कहाँ = kahan | یہاں = यहाँ = yahan | وہاں = वहाँ = wahan
زیادہ = ज़्यादा = zyada | تھوڑا = थोड़ा = thoda | تھوڑی = थोड़ी = thodi | بہت = बहुत = bohat | ایک = एक = ek | پہلے = पहले = pehle | پہلا = पहला = pehla | پہلی = पहली = pehli
بعد = बाद = baad | طرح = तरह = tarah | طرف = तरफ़ = taraf | وقت = वक़्त = waqt | شروع = शुरू = shuru | ختم = ख़त्म = khatam | صحیح = सही = sahi | غلط = ग़लत = ghalat
ٹھیک = ठीक = theek | مثال = मिसाल = misaal | مثالوں = मिसालों = misaalon | مثالیں = मिसालें = misaalein | بالکل = बिल्कुल = bilkul | بلکل = बिल्कुल = bilkul
استعمال = इस्तेमाल = istemal | ذریعے = ज़रिए = zariye | یعنی = यानी = yani | فوراً = फ़ौरन = foran | تقریباً = तक़रीबन = taqreeban | مثلاً = मसलन = maslan
مکمل = मुकम्मल = mukammal | مزید = मज़ीद = mazeed | جبکہ = जबकि = jabke | بجائے = बजाय = bajaye | دوبارہ = दोबारा = dobara | علاوہ = अलावा = ilawa | آیندہ = आइंदा = aainda | آئندہ = आइंदा = aainda
مشق = मश्क़ = mashq | باری = बारी = baari | شرط = शर्त = shart | درست = दुरुस्त = durust | عمل = अमल = amal | عدد = अदद = adad | اعداد = आदाद = aadaad | طور = तौर = taur
پتہ = पता = pata | پتا = पता = pata | فائدہ = फ़ायदा = fayda | طریقہ = तरीक़ा = tareeqa | طریقے = तरीक़े = tareeqe | پیچیدہ = पेचीदा = pechida | ترتیب = तरतीब = tarteeb
رکیں = रुकें = rukein | رک = रुक = ruk | روکیں = रोकें = rokein | سیکھیں = सीखें = seekhein | سمجھیں = समझें = samjhein | دیکھیں = देखें = dekhein | لکھیں = लिखें = likhein
کریں = करें = karein | چلیں = चलें = chalein | رہیں = रहें = rahein | لیں = लें = lein | دیں = दें = dein | چاہیے = चाहिए = chahiye | چاہیں = चाहें = chahein
چھوٹا = छोटा = chhota | چھوٹی = छोटी = chhoti | چھوٹے = छोटे = chhote | بڑا = बड़ा = bada | بڑی = बड़ी = badi | بڑے = बड़े = bade | روپے = रुपये = rupay | سا = सा = sa | سی = सी = si
ایسا = ऐसा = aisa | ایسی = ऐसी = aisi | ایسے = ऐसे = aise | جیسا = जैसा = jaisa | جیسی = जैसी = jaisi | جیسے = जैसे = jaise | کیسا = कैसा = kaisa | کیسی = कैसी = kaisi | ویسے = वैसे = waise
آج = आज = aaj | دن = दिन = din | دوستو = दोस्तो = dosto | کوشش = कोशिश = koshish | خود = ख़ुद = khud | یاد = याद = yaad | سوال = सवाल = sawal | جواب = जवाब = jawab
میرے = मेरे = mere | مہربانی = मेहरबानी = meherbani | وعلیکم = वालेकुम = walaikum | نیچے = नीचे = neeche | تاکہ = ताकि = taake | دیر = देर = der | دونوں = दोनों = dono
کیجیے = कीजिए = kijiye | دیجیے = दीजिए = dijiye | اگلا = अगला = agla | اگلی = अगली = agli | اگلے = अगले = agle | مسئلہ = मसला = masla | جاروس = Jarvis | حجم = हज्म = hajm
لوپ = loop | لوپس = loops | لوپز = loops | کوڈ = code | ویڈیو = video | ویڈیوز = videos | چینل = channel | سبسکرائب = subscribe | سبسکرایب = subscribe | لائک = like | شیئر = share | کمنٹ = comment
کمپیوٹر = computer | پروگرام = program | پروگراموں = programs | پروگرامنگ = programming | پروگرامر = programmer | اسکرین = screen | سکرین = screen | نمبر = number | ڈیٹا = data | فائل = file | ویب = web | ایپ = app
ارے = array | آرے = array | ویری ایبل = variable | ویریبل = variable | ویلیو = value | فنکشن = function | فنکشنز = functions | کلاس = class | لسٹ = list | انڈیکس = index | سٹرنگ = string | اسٹرنگ = string
کنٹرول = control | ٹیکنیک = technique | سیریز = series | کالم = column | ٹیبل = table | نیسٹڈ = nested | نستڈ = nested | نیسٹیڈ = nested | بریک = break | کنٹینیو = continue | آؤٹ = out | پٹ = put | پرنٹ = print | پائتھون = Python | پائیتھون = Python
انٹرنیٹ = internet | موبائل = mobile | فون = phone | لیپ ٹاپ = laptop | گوگل = Google | یوٹیوب = YouTube | ویب سائٹ = website | آن = on | آف = off | آن لائن = online | ٹیسٹ = test | لیول = level | سسٹم = system
"""

# کیا is "kiyā" (done) before these words: کیا جاتا ہے. Otherwise it is mostly "kyā" (what).
DONE = {"گیا", "جا", "جاتا", "جائے", "جاۓ", "جانا", "جانے", "کرتے", "کرتا", "کرتی"}


def bare(word: str) -> str:
    """One way of writing a word: without small vowel signs, and with the Urdu instead of the Arabic letters."""
    word = unicodedata.normalize("NFC", word).translate(str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ه": "ہ", "ۂ": "ہ", "ۀ": "ہ"}))
    return re.sub("[\u0610-\u061a\u064c-\u065f\u0670\u06d6-\u06ed]", "", word)  # \u064b stays: فوراً.


def _own() -> dict[str, tuple[str, str]]:
    own = {}
    for item in re.split(r"[|\n]", WORDS.strip()):
        urdu, *others = [part.strip() for part in item.split("=")]
        own[urdu] = (others[0], others[-1])
    return own


@functools.cache
def known() -> dict[str, tuple[str, str]]:
    """Urdu word: (Hindi letters, Roman). Read once, when the first script needs it."""
    words = {}
    for line in LIST.read_text(encoding="utf-8").splitlines():
        urdu, hindi, roman = line.split("\t")
        words[urdu] = (hindi, roman)
    return {**words, **_own()}


def split_words(text: str) -> list[str]:
    """The words with their signs. A sign that stands alone belongs to the word before it."""
    words = []
    text = re.sub(f"(?<=[{URDU}])(?=[A-Za-z])|(?<=[A-Za-z])(?=[{URDU}])", " ", text)  # The AI sometimes forgets a space.
    for word in text.split():
        if words and not re.search(r"\w", word):
            words[-1] += word
        else:
            words.append(word)
    return words


def unknown_words(text: str, learned: dict) -> list[str]:
    """The Urdu words that neither the word list nor JARVIS knows yet, each once."""
    return [word for word in dict.fromkeys(map(bare, URDU_WORD.findall(text))) if word not in known() and word not in learned]


def _context(word: str, earlier: list[str], after: str, question: bool) -> tuple[str, str] | None:
    """Words that are written the same but spoken differently. `earlier`: the words before it in its sentence."""
    if word == "کیا" and earlier and (after in DONE or ("نے" in earlier[:-1] and not question and after in ("", "ہے", "تھا", "ہو", "اور"))):
        return "किया", "kiya"
    if word == "میں" and (not earlier or after in ("نے", "ہوں")):
        return "मैं", "main"
    return None


def convert(text: str, learned: dict) -> tuple[list[str], list[str], list[str]]:
    """The words of a text in Urdu, Hindi and Roman letters. The three lists always have the same length,
    so a word that is spoken can be shown in every subtitle at the right moment.
    A word that nobody knows stays in Urdu letters."""
    urdu, hindi, roman = split_words(text), [], []
    plain = [bare("".join(URDU_WORD.findall(word))) for word in urdu]
    ends = [word.rstrip("\"')")[-1:] in tuple(".?!۔؟") for word in urdu]
    first = 0  # Where the sentence of this word begins.
    for number, word in enumerate(urdu):
        if number and ends[number - 1]:
            first = number
        last = next((n for n in range(number, len(urdu)) if ends[n]), len(urdu) - 1)
        after = plain[number + 1] if number < last else ""
        earlier, question, starts = plain[first:number], urdu[last][-1] in "?؟", number == first

        def look_up(match: re.Match, which: int) -> str:
            found = bare(match[0])
            one = _context(found, earlier, after, question) or known().get(found) or learned.get(found)
            return one[which] if one else match[0]

        hindi.append(URDU_WORD.sub(lambda match: look_up(match, 0), word).translate(HINDI_SIGNS))
        latin = URDU_WORD.sub(lambda match: look_up(match, 1), word).translate(SIGNS)
        roman.append(re.sub(r"[a-z]", lambda first: first[0].upper(), latin, count=1) if starts and latin[:1].islower() else latin)
    return urdu, hindi, roman
