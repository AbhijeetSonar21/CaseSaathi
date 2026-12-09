"""IR validation and helpers (no database)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from services.documents import fonts, openers
from services.documents.ir import (
    BLANK_RE,
    Document,
    Heading,
    NumberedPara,
    PageSpec,
    Para,
    Run,
    block_text,
    clone_with_new_ids,
    document_text,
    find_placeholders,
    parse_document,
    renumber,
    replace_range,
)
from services.documents.legacy import ir_from_text


def test_document_roundtrip_and_discriminated_blocks():
    doc = Document(doc_type="affidavit", blocks=[Heading(runs=[Run(text="AFFIDAVIT")]), NumberedPara(number=9, runs=[Run(text="That x.")])])
    data = doc.model_dump(mode="json")
    again = parse_document(data)
    assert [b.type for b in again.blocks] == ["heading", "numbered_para"]
    assert again.blocks[1].number == 1, "numbers are renumbered on parse"
    assert data["schema_version"] == 1


def test_invalid_structures_are_rejected():
    with pytest.raises(ValidationError):
        parse_document({"blocks": [{"type": "unknown"}]})
    with pytest.raises(ValidationError):
        parse_document({"page": {"font_size_pt": 100}, "blocks": []})
    with pytest.raises(ValidationError):
        parse_document({"page": {"size": "Foolscap"}, "blocks": []})


def test_duplicate_block_ids_are_repaired():
    a = Para(id="same", runs=[Run(text="a")])
    b = Para(id="same", runs=[Run(text="b")])
    doc = parse_document(Document(blocks=[a, b]).model_dump(mode="json"))
    assert doc.blocks[0].id != doc.blocks[1].id


def test_placeholder_detection():
    text = "Aged [Deponent's age] years, born on [1] and ____ at [Place]; see [12]."
    found = [t for _s, _e, t in find_placeholders(text)]
    assert found == ["[Deponent's age]", "[Place]"], "bare numbers in brackets are not placeholders"
    assert BLANK_RE.search("sign ____")


def test_replace_range_keeps_formatting_and_citations():
    runs = [Run(text="Hello ", bold=True, source_ids=["f1"]), Run(text="brave new world", source_ids=["f2"])]
    out = replace_range(runs, 6, 11, "BRAVE")
    assert "".join(r.text for r in out) == "Hello BRAVE new world"
    assert out[0].bold is True
    assert replace_range(runs, 0, 0, ">> ")[0].text.startswith(">> ")
    assert "".join(r.text for r in replace_range(runs, 100, 200, "!")) == "Hello brave new world!"


def test_clone_with_new_ids_renews_every_id():
    p = NumberedPara(runs=[Run(text="x")])
    c = clone_with_new_ids(p)
    assert c.id != p.id and c.runs[0].text == "x"


def test_document_text_is_plain_and_ordered():
    doc = Document(blocks=[Heading(runs=[Run(text="TITLE")]), NumberedPara(runs=[Run(text="That one.")]), Para(runs=[Run(text="Closing.")])])
    renumber(doc)
    assert document_text(doc) == "TITLE\n\n1. That one.\n\nClosing."
    assert block_text(doc.blocks[1]) == "1. That one."


def test_legacy_text_becomes_blocks():
    doc = ir_from_text("CASE BRIEF\n\n1. That first.\n2) That second.\nPlain line.", "case_brief", "Brief", "en")
    assert [b.type for b in doc.blocks] == ["heading", "numbered_para", "numbered_para", "para"]
    assert [b.number for b in doc.blocks if b.type == "numbered_para"] == [1, 2]
    assert ir_from_text("", "x", "t", "en").blocks == []


def test_page_spec_bounds():
    assert PageSpec().margins_mm.left_mm == 38.1 and PageSpec().size == "A4"
    with pytest.raises(ValidationError):
        PageSpec(line_spacing=9)


@pytest.mark.parametrize(
    "text,script",
    [("शपथपत्र", "Deva"), ("అఫిడవిట్", "Telu"), ("உறுதிமொழி", "Taml"), ("ಪ್ರಮಾಣ", "Knda"), ("സത്യവാങ്മൂലം", "Mlym"),
     ("સોગંદનામું", "Gujr"), ("হলফনামা", "Beng"), ("ਹਲਫ਼ਨਾਮਾ", "Guru"), ("ଶପଥ", "Orya")],
)
def test_every_script_has_a_font(text, script):
    assert fonts.dominant_script(text) == script
    assert "Noto" in fonts.cs_font_for(script)
    assert fonts.required_fonts(text)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("पुणे ४११0३८", "पुणे ४११०३८"),         # one stray ASCII digit inside a native PIN code
        ("Pune 411038", "Pune 411038"),          # all ASCII: untouched
        ("फ्लॅट ३०२, पुणे ४११०३८", "फ्लॅट ३०२, पुणे ४११०३८"),  # already consistent
        ("कलम 12/A", "कलम 12/A"),               # ASCII-only tokens stay
    ],
)
def test_localised_strings_get_consistent_digits(text, expected):
    from services.documents.localise import unify_digits

    assert unify_digits(text) == expected


def test_case_line_is_in_the_drafts_language_for_core_languages():
    from services.documents.compose import case_line

    assert case_line("RCS/2026/412", "", "en") == "Regular Civil Suit No. RCS/2026/412"
    assert case_line("RCS/2026/412", "", "mr").endswith("क्र. RCS/2026/412") and "Civil" not in case_line("RCS/2026/412", "", "mr")
    assert "Suit" not in case_line("RCS/2026/412", "", "te") and "RCS/2026/412" in case_line("RCS/2026/412", "", "te")
    assert case_line("XYZ-1", "", "hi") == "प्रकरण क्र. XYZ-1"
    assert case_line("RCS/2026/412", "", "kn") == "Regular Civil Suit No. RCS/2026/412"  # other languages keep English


@pytest.mark.parametrize(
    "proposed,original,expected",
    [
        ("1. That the Plaintiff owns the land.", "That the Plaintiff owns land.", "That the Plaintiff owns the land."),
        ("2) That it happened.", "That it happened.", "That it happened."),
        ("(3) That it happened.", "That it happened.", "That it happened."),
        ("[4] That it happened.", "That it happened.", "That it happened."),
        ("१. मी वादी आहे.", "मी वादी आहे.", "मी वादी आहे."),
        ("(a) the first prayer", "the first prayer", "the first prayer"),
        ("(iv) the fourth item", "the fourth item", "the fourth item"),
        ("5 - That it happened.", "That it happened.", "That it happened."),
        ("2.5 acres were encroached.", "Land was encroached.", "2.5 acres were encroached."),      # a number in the sentence
        ("12 July 2020 was the date.", "The date was fixed.", "12 July 2020 was the date."),
        ("1. That it happened.", "1. That it happened.", "1. That it happened."),                  # the author's own text
        ("1.", "That it happened.", "1."),                                                         # never empties the text
    ],
)
def test_strip_enumeration(proposed, original, expected):
    assert openers.strip_enumeration(proposed, original) == expected


@pytest.mark.parametrize(
    "text,lang,expected",
    [
        ("द कि मैं उपरोक्त मामले में वादी हूँ।", "hi", "यह कि मैं उपरोक्त मामले में वादी हूँ।"),
        ("दैट कि प्रतिवादी ने कब्जा किया।", "hi", "यह कि प्रतिवादी ने कब्जा किया।"),
        ("द, कि मैं वादी हूँ।", "hi", "यह कि मैं वादी हूँ।"),
        ("That मैं वादी हूँ।", "hi", "यह कि मैं वादी हूँ।"),
        ("यह कि मैं वादी हूँ।", "hi", "यह कि मैं वादी हूँ।"),                        # already right
        ("द कि मी वादी आहे.", "mr", "की, मी वादी आहे."),
        ("यह कि मी वादी आहे.", "mr", "की, मी वादी आहे."),                          # Hindi opener in Marathi
        ("That मी वादी आहे.", "mr", "की, मी वादी आहे."),
        ("की, मी वादी आहे.", "mr", "की, मी वादी आहे."),
        ("That the plaintiff owns the land.", "hi", "That the plaintiff owns the land."),   # English text is not touched
        ("द कि I am the plaintiff.", "en", "द कि I am the plaintiff."),                    # other languages untouched
        ("विवाद कि सुनवाई हुई।", "hi", "विवाद कि सुनवाई हुई।"),                           # "द" inside a word is not the opener
    ],
)
def test_fix_opener(text, lang, expected):
    assert openers.fix_opener(text, lang) == expected


def test_find_bad_opener_points_at_the_wrong_words():
    s, e, found, expected = openers.find_bad_opener("द कि मैं वादी हूँ।", "hi")
    assert found == "द कि" and expected == "यह कि" and (s, e) == (0, 5)
    assert openers.find_bad_opener("यह कि मैं वादी हूँ।", "hi") is None
    assert openers.find_bad_opener("मैं कहता हूँ द कि वह आया।", "hi")[2] == "द कि"   # also inside a paragraph
    assert openers.find_bad_opener("द कि", "en") is None
