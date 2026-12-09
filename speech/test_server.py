"""
Checks for the speech service's own logic (no model needed).

    docker compose exec -T speech python test_server.py
"""

from server import DEFAULT_LANGUAGE, drop_repeated_boundary, normalise_language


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


if __name__ == "__main__":
    test_language_names_and_codes()
    test_repeated_words_at_an_utterance_cut_are_dropped()
    print("speech service checks passed")
