"""Hindi text rules (talkative.hindi_text). Every sentence is made up."""
import pytest

from talkative.hindi_text import convert


@pytest.mark.parametrize("style, spoken, typed", [
    ("roman", "तुम कब आओगे", "Tum kab aaoge?"),
    ("devanagari", "आज आठ परसेंट ब्याज मिलेगा", "आज 8% ब्याज मिलेगा।"),
    ("devanagari", "उम्म मैं मैं शाम को आऊँगा", "मैं शाम को आऊँगा।"),
    ("devanagari", "तीन सौ रुपये भेज दो", "₹300 भेज दो।"),
    ("mixed", "पासवर्ड का लिंक भेजो", "Password का link भेजो।"),
])
def test_convert(style, spoken, typed):
    assert convert(spoken, style) == typed
