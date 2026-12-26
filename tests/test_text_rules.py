"""Text rules: pure functions, no models, microphone, windows or network.
Every sentence here is made up for the test."""
import pytest

from talkative.articles import fix_articles
from talkative.bullets import format_bullets
from talkative.numbers import format_numbers
from talkative.self_correction import apply_self_corrections
from talkative.spoken_symbols import apply_spoken_symbols

B = chr(0x2022) + " "


@pytest.mark.parametrize("spoken, typed", [
    ("The meeting is at three thirty.", "The meeting is at 3:30."),
    ("The bakery made two hundred loaves.", "The bakery made 200 loaves."),
    ("Sales went up twenty percent.", "Sales went up 20%."),
    ("I have 2 cats.", "I have two cats."),
])
def test_numbers(spoken, typed):
    assert format_numbers(spoken) == typed


@pytest.mark.parametrize("spoken, typed", [
    ("First, water the plants. Second, feed the fish.",
     f"{B}Water the plants\n{B}Feed the fish"),
    ("First point, water the plants. Second point feed the fish.",
     f"{B}Water the plants\n{B}Feed the fish"),
    ("First point - pack the bags. Second point - lock the door.",
     f"{B}Pack the bags\n{B}Lock the door"),
])
def test_bullets(spoken, typed):
    assert format_bullets(spoken) == typed


@pytest.mark.parametrize("text", [
    "The first time we met, it was raining.",
    "Wait a second, the kettle is boiling.",
    "First, point the lamp down. Then sit.",
])
def test_prose_is_not_a_list(text):
    assert format_bullets(text) == text


@pytest.mark.parametrize("spoken, typed", [
    ("The picnic is on Friday, sorry, I mean Saturday.", "The picnic is on Saturday."),
    ("Put the vase on the chair, sorry I mean on the desk.", "Put the vase on the desk."),
])
def test_self_correction(spoken, typed):
    assert apply_self_corrections(spoken) == typed


def test_sorry_alone_is_kept():
    text = "She said she was sorry about the broken cup."
    assert apply_self_corrections(text) == text


@pytest.mark.parametrize("spoken, typed", [
    ("We saw a elephant.", "We saw an elephant."),
    ("He waited for a hour.", "He waited for an hour."),
    ("The plant is a evergreen.", "The plant is an evergreen."),
])
def test_articles(spoken, typed):
    assert fix_articles(spoken) == typed


@pytest.mark.parametrize("spoken, typed", [
    ("Open recipes dot py now.", "Open recipes.py now."),
    ("Call api dot github dot com today.", "Call api.github.com today."),
    ("The shop is flowers dot in.", "The shop is flowers.in."),
])
def test_spoken_dot(spoken, typed):
    assert apply_spoken_symbols(spoken) == typed


@pytest.mark.parametrize("text", [
    "He wore a polka dot shirt.",
    "She likes the polka dot app.",
    "Put a red dot in.",
    "Join the dot that is left.",
])
def test_dot_as_a_word_stays(text):
    assert apply_spoken_symbols(text) == text
