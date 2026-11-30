from __future__ import annotations

import re

from cddw.review_cockpit.api import Request, handle_request


def page() -> str:
    response = handle_request(Request("GET", "/"), ())
    assert response.status == 200
    return response.body.decode("utf-8")


def test_the_page_hints_the_keyboard_path() -> None:
    html = page()
    assert 'id="keys"' in html
    for token in ("j/k", "a approve", "o override", "b send back", "/ search"):
        assert token in html


def test_the_key_map_is_exactly_the_five_commands() -> None:
    block = re.search(r"const handlers = \{(.+?)\};", page(), re.S)
    assert block is not None
    keys = set(re.findall(r"^\s*(\w+):", block.group(1), re.M))
    assert keys == {"j", "k", "a", "o", "b"}


def test_typing_and_an_open_dialog_are_guarded() -> None:
    html = page()
    handler = html[html.index("function onKeydown") :]
    assert handler.index("if (isTyping(event.target))") < handler.index("const handlers")
    assert 'if (document.getElementById("override-form").open) return;' in html
    assert 'tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA"' in html


def test_search_focuses_the_filter_and_enter_takes_the_first_match() -> None:
    html = page()
    assert 'if (event.key === "/") {' in html
    assert "filter.focus();" in html
    assert "if (shown.length) select(shown[0].claim_id);" in html


def test_movement_stays_inside_the_filtered_queue() -> None:
    html = page()
    assert "const shown = shownCards();" in html
    assert "Math.min(Math.max(index + delta, 0), shown.length - 1)" in html
