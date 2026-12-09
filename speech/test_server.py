"""
Checks for the speech service's own logic (no model needed).

    docker compose exec -T speech python test_server.py
"""

from server import DEFAULT_LANGUAGE, choose_language, drop_repeated_boundary, normalise_language


def test_language_names_and_codes() -> None:
    assert normalise_language("hi") == "hi"
    assert normalise_language("HI-EN") == "hi"
    assert normalise_language("mr-IN") == "mr"
    assert normalise_language("Telugu") == "te"
    assert normalise_language("od") == "or"  # the app's code for Odia; the models use "or"
    assert normalise_language("english") == "en"
    assert normalise_language("") == DEFAULT_LANGUAGE
    assert normalise_language("auto") == DEFAULT_LANGUAGE
    assert normalise_language("xx") == DEFAULT_LANGUAGE


def test_repeated_words_at_an_utterance_cut_are_dropped() -> None:
    assert drop_repeated_boundary("दीवार तीन फुट अंदर है अब", "अब मुझे कोर्ट से") == "मुझे कोर्ट से"
    assert drop_repeated_boundary("the next hearing is", "hearing is on Monday") == "on Monday"
    assert drop_repeated_boundary("no overlap here", "fresh words") == "fresh words"
    assert drop_repeated_boundary("same", "same") == ""


def test_english_speech_uses_the_english_model_whatever_the_hint() -> None:
    assert choose_language("hi", "en") == "en"  # an English question on a Hindi case
    assert choose_language("mr", "en") == "en"
    assert choose_language(None, "en") == "en"


def test_an_indian_language_hint_stands_for_indian_speech() -> None:
    assert choose_language("mr", "hi") == "mr"  # Marathi and Hindi are easy to confuse: the case's language wins
    assert choose_language("hi", "hi") == "hi"
    assert choose_language("hi", None) == "hi"  # too short to tell, or detection off
    assert choose_language("hi", "te") == "te"  # Telugu on a Hindi case: different language families, told apart
    assert choose_language("ta", "kn") == "ta"  # within one family the case's language stands


def test_indian_speech_with_an_english_or_missing_hint_uses_what_was_heard() -> None:
    assert choose_language("en", "te") == "te"
    assert choose_language("auto", "ta") == "ta"
    assert choose_language("en", "fr") == DEFAULT_LANGUAGE  # not English, not supported: the default
    assert choose_language(None, None) == DEFAULT_LANGUAGE


if __name__ == "__main__":
    test_language_names_and_codes()
    test_repeated_words_at_an_utterance_cut_are_dropped()
    test_english_speech_uses_the_english_model_whatever_the_hint()
    test_an_indian_language_hint_stands_for_indian_speech()
    test_indian_speech_with_an_english_or_missing_hint_uses_what_was_heard()
    print("speech service checks passed")
