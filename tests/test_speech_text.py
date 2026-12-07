"""What the voice is handed: links, paths, prices and signs as words (core/speech_text.py)."""
from jaeger_agent.core.speech_text import as_spoken


def test_a_link_a_price_and_a_sign_are_said_as_words():
    said = as_spoken("Read https://www.docs.example.com/guide?x=1, it costs $5.50 and x >= 3")
    assert said == "Read docs dot example dot com, it costs 5 dollars and 50 cents and x greater than or equal to 3"
    assert as_spoken("See [the guide](https://example.com/a) in src/app/main.py for $1") == \
        "See the guide in src slash app slash main dot py for 1 dollar"


def test_code_is_not_read_out_and_plain_lines_are_untouched():
    assert as_spoken("Run this:\n```sh\nrm -rf x\n```\nThen wait.") == "Run this: (there is code here) Then wait."
    for line in ("Hello there,  my friend.", "[laugh] That is 3/4 of it.", "Either/or works."):
        assert as_spoken(line) == line
