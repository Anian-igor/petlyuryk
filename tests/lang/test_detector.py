from __future__ import annotations

import pytest

from petlyuryk.lang import Detector, DetectorConfig, Lexicon, StaticScorer, label_token, tokenize

# Без exceptions.txt: його веде власник, і тести не мають від нього залежати.
LEX = Lexicon.default().without_exceptions()


@pytest.fixture
def detector() -> Detector:
    return Detector(lexicon=LEX, scorer=None)


# --- токенізація ----------------------------------------------------------------------------


def test_tokenize_drops_links_mentions_commands_and_latin() -> None:
    text = "@vasya глянь https://t.me/x /start #новини hello Київ"
    assert tokenize(text) == ["глянь", "київ"]


def test_tokenize_normalizes_apostrophes() -> None:
    assert tokenize("Зв’язок, п`ять, м'ясо") == ["зв'язок", "п'ять", "м'ясо"]


def test_tokenize_maps_latin_homoglyphs_inside_cyrillic_words() -> None:
    # латинські i, o, e, p всередині кириличних слів
    assert tokenize("Привiт, сьогоднi") == ["привіт", "сьогодні"]
    assert tokenize("пpивет") == ["привет"]


# --- мітки слів -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "word",
    [
        "это",
        "мы",
        "съесть",
        "всё",
        "знаешь",
        "ночь",
        "кажется",
        "оказался",
        "другие",
        "истории",
        "россия",
        "его",
        "новое",
        "новая",
        "знает",
        "делают",
        "смотреть",
        "разговор",
        "рассказ",
        "отправил",
    ],
)
def test_russian_markers(word: str) -> None:
    assert label_token(word, LEX).label == "ru"


@pytest.mark.parametrize(
    "word",
    [
        "привіт",
        "їжа",
        "є",
        "ґанок",
        "м'ясо",
        "хлопець",
        "його",
        "життя",
        "питання",
        "робити",
        "малювати",
        "будемо",
        "що",
        "буде",
        "вже",
    ],
)
def test_ukrainian_markers(word: str) -> None:
    assert label_token(word, LEX).label == "uk"


# Українські слова, які схожі на російські шаблони. Жодне не має отримати мітку ru.
UKRAINIAN_LOOKALIKES = (
    "шия шию мию відкрию закрию помию вию кия зграя алое демо "
    "разом разу раса расизм растр отже ото отара отаман отрута отримати отвір отець "
    "поет пакет бюджет сюжет хокей музей людей герой канал вокзал футбол пил тил посол орел котел "
    "лежать стоять сидять кричать мовчать чекать казать тримать знать стать гулять "
    "кажуть можуть будуть ходять говорять будем можем учиться хороший сказала говорила знала "
    "купить любить робить дома город так там мама давай завтра да но ладно"
).split()


@pytest.mark.parametrize("word", UKRAINIAN_LOOKALIKES)
def test_ukrainian_lookalikes_are_not_russian(word: str) -> None:
    assert label_token(word, LEX).label != "ru"


def test_exceptions_override_everything() -> None:
    lex = LEX.with_exceptions({"Путин", "что"})
    assert label_token("что", lex).label == "exception"
    detector = Detector(lexicon=lex, scorer=None)
    assert detector.detect("Что").lang == "UNKNOWN"
    assert detector.detect("путин хуйло").lang == "UNKNOWN"


def test_lexicons_are_consistent() -> None:
    assert not LEX.ru & LEX.uk
    assert all(not set(w) & set("іїєґ") for w in LEX.ru), "у ru_words.txt є українські літери"
    assert all(not set(w) & set("ыэъё") for w in LEX.uk), "у uk_words.txt є російські літери"
    assert [w for w in LEX.ru if label_token(w, LEX).label != "ru"] == []
    assert [w for w in LEX.uk if label_token(w, LEX).label != "uk"] == []


# --- рішення --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Что", "RU"),
        ("Спасибо!", "RU"),
        ("Дякую", "UK"),
        ("Так", "UNKNOWN"),
        ("ок", "UNKNOWN"),
        ("😂😂😂", "UNKNOWN"),
        ("и", "UNKNOWN"),  # менше двох літер — ніколи не RU
    ],
)
def test_single_word(detector: Detector, text: str, lang: str) -> None:
    assert detector.detect(text).lang == lang


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        # 6 uk + 1 ru = 0.857 → UK
        ("Сейчас ми підемо до бабусі на вечерю, бо вона чекає", "UK"),
        # 5 uk + 1 ru = 0.833 → RU
        ("Вообще ми підемо до бабусі, бо чекає", "RU"),
        # спільні слова не входять у частку
        ("Ну шо, ідемо, сейчас буде", "RU"),
    ],
)
def test_phrase_threshold(detector: Detector, text: str, lang: str) -> None:
    assert detector.detect(text).lang == lang


def test_threshold_is_configurable() -> None:
    strict = Detector(lexicon=LEX, config=DetectorConfig(uk_min_share=0.9), scorer=None)
    lenient = Detector(lexicon=LEX, config=DetectorConfig(uk_min_share=0.5), scorer=None)
    text = "Сейчас ми підемо до бабусі на вечерю, бо вона чекає"  # 0.857
    assert strict.detect(text).lang == "RU"
    assert lenient.detect(text).lang == "UK"


def test_quotes_are_ignored(detector: Detector) -> None:
    assert detector.detect("Він написав «что вы делаете», я в шоці").lang == "UK"
    assert detector.detect('Мама каже: "ешь суп"').lang == "UK"


def test_quote_only_message_is_judged_as_is(detector: Detector) -> None:
    assert detector.detect("«Ну и что»").lang == "RU"


def test_quotes_count_when_nothing_ukrainian_around(detector: Detector) -> None:
    # рішення власника: цитата без жодного українського слова навколо — це російське повідомлення
    assert detector.detect("Ахахах, «спасибо за внимание» 😂").lang == "RU"
    assert detector.detect("Цитую: “мы никогда не сдадимся”. Ну-ну.").lang == "RU"


def test_quotes_can_be_counted_when_disabled() -> None:
    d = Detector(lexicon=LEX, config=DetectorConfig(ignore_quotes=False), scorer=None)
    assert d.detect("Він написав «что вы делаете тут вообще», я в шоці").lang == "RU"


# --- оцінювач (lingua) ----------------------------------------------------------------------


def test_scorer_is_not_asked_when_markers_exist() -> None:
    scorer = StaticScorer(1.0)
    Detector(lexicon=LEX, scorer=scorer).detect("Привіт, як справи?")
    assert scorer.calls == []


def test_scorer_decides_neutral_phrases() -> None:
    assert Detector(lexicon=LEX, scorer=StaticScorer(0.9)).detect("Давай завтра в кино").lang == "RU"
    assert Detector(lexicon=LEX, scorer=StaticScorer(0.5)).detect("Давай завтра в кино").lang == "UNKNOWN"
    assert Detector(lexicon=LEX, scorer=StaticScorer(0.1)).detect("Давай завтра в кино").lang == "UK"


def test_scorer_receives_only_neutral_words() -> None:
    scorer = StaticScorer(0.0)
    Detector(lexicon=LEX.with_exceptions({"петро"}), scorer=scorer).detect("Петро, давай завтра")
    assert scorer.calls == ["давай завтра"]


def test_single_neutral_word_needs_high_confidence_and_length() -> None:
    assert Detector(lexicon=LEX, scorer=StaticScorer(0.85)).detect("Ладно").lang == "UNKNOWN"
    assert Detector(lexicon=LEX, scorer=StaticScorer(0.95)).detect("Ладно").lang == "RU"
    short = StaticScorer(0.99)
    assert Detector(lexicon=LEX, scorer=short).detect("Да").lang == "UNKNOWN"
    assert short.calls == []  # коротше 4 літер — оцінювач не питаємо


def test_detection_explains_itself(detector: Detector) -> None:
    det = detector.detect("Я тебя люблю")
    assert det.is_russian
    assert det.ru_tokens == 1 and det.uk_tokens == 0
    assert "частка uk" in det.reason
    assert [t.text for t in det.tokens] == ["я", "тебя", "люблю"]


@pytest.mark.parametrize(
    "text",
    ["ахахахахах", "хахахахах", "хехе", "хіхіхіхіхіхіхі", "ахпхпхпхпхпх", "ОООООО", "АААААААААА", "ІІІІІІІ"],
)
def test_laughs_and_repeats_are_not_russian(text: str) -> None:
    assert Detector().detect(text).lang != "RU"


def test_require_ru_marker_blocks_scorer_only_ru() -> None:
    lenient = Detector(lexicon=LEX, scorer=StaticScorer(0.99))
    strict = Detector(lexicon=LEX, scorer=StaticScorer(0.99), config=DetectorConfig(require_ru_marker=True))
    for text in ["мовчить ющенко", "Красиво поют", "Давай завтра в кино"]:
        assert lenient.detect(text).lang == "RU"
        assert strict.detect(text).lang == "UNKNOWN"
    # явні маркери працюють як і раніше
    assert strict.detect("Что ты вообще несёшь?").lang == "RU"
    assert strict.detect("тогда").lang == "RU"
    # українська за оцінювачем лишається українською
    uk = Detector(lexicon=LEX, scorer=StaticScorer(0.01), config=DetectorConfig(require_ru_marker=True))
    assert uk.detect("мовчить ющенко").lang == "UK"
