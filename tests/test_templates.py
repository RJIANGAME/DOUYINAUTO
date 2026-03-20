import logging

from douyinauto.templates import render_template


def test_render_template_replaces_known_placeholders(caplog) -> None:
    caplog.set_level(logging.WARNING)

    rendered = render_template(
        "By [author] - [title] - [missing]",
        {"author": "alice", "title": "hello"},
        logger=logging.getLogger("test"),
    )

    assert rendered == "By alice - hello - [missing]"


def test_render_template_preserves_unknown_placeholders(caplog) -> None:
    caplog.set_level(logging.WARNING)

    render_template(
        "[missing]",
        {},
        logger=logging.getLogger("test"),
    )

    assert "Unknown template placeholder" in caplog.text
