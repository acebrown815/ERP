"""Rich text from the editor is cleaned before it is stored (app/core/rich_text.py)."""

from app.core.rich_text import clean, clean_inline, text_of


def test_an_outline_keeps_headings_sections_and_list_items() -> None:
    from app.core.rich_text import outline_of

    report = (
        "<h3>1. Calisen – Development Work<br></h3><p>1.3. EMH-142<br>- Ahead of the EDF demo.</p>"
        "<h3><br>2. AI Training</h3><ul><li><p>Outlier</p><ul><li>Anastas account</li></ul></li></ul>"
    )
    assert outline_of(report).splitlines() == [
        "## 1. Calisen – Development Work",
        "1.3. EMH-142",
        "- Ahead of the EDF demo.",
        "## 2. AI Training",
        "- Outlier",
        "  - Anastas account",
    ]
    assert outline_of("Plain text\nstays") == "Plain text\nstays"


def test_keeps_the_editors_formatting() -> None:
    value = "<p>Shipped <strong>login</strong> and <em>search</em></p><ul><li>one</li><li>two</li></ul>"
    assert clean(value) == value


def test_removes_scripts_handlers_and_unsafe_links() -> None:
    out = clean(
        '<p onclick="steal()">Hi<script>alert(1)</script></p>'
        '<img src=x onerror="alert(1)"><a href="javascript:alert(1)">x</a><iframe src="https://evil"></iframe>'
    )
    for bad in ("script", "onclick", "onerror", "<img", "javascript:", "iframe"):
        assert bad not in out
    assert "<p>Hi</p>" in out


def test_links_open_without_access_to_the_page() -> None:
    out = clean('<p><a href="https://example.com" target="_self">site</a></p>')
    assert 'href="https://example.com"' in out
    assert 'rel="noopener noreferrer nofollow"' in out


def test_plain_text_becomes_paragraphs_and_is_escaped() -> None:
    assert (
        clean("First line\nsecond line\n\nCost < 5 & falling")
        == "<p>First line<br>second line</p><p>Cost &lt; 5 &amp; falling</p>"
    )


def test_an_empty_editor_counts_as_empty() -> None:
    assert clean("<p></p>") == ""
    assert clean("<p>&nbsp;</p><p><br></p>") == ""
    assert text_of("<p><strong>Done</strong></p>") == "Done"


def test_a_plan_line_keeps_text_formatting_only() -> None:
    assert clean_inline("Ship <strong>export</strong> <a href='https://x.dev'>PR</a>", 2000) == (
        'Ship <strong>export</strong> <a href="https://x.dev" rel="noopener noreferrer nofollow">PR</a>'
    )
    assert clean_inline("<p>Para</p><ul><li>item</li></ul><script>x()</script>", 2000) == "Paraitem"
    assert clean_inline("A < B & C", 2000) == "A &lt; B &amp; C"
    assert clean_inline("<p> </p>", 2000) == ""


def test_a_long_plan_line_is_cut_without_breaking_the_html() -> None:
    out = clean_inline("<strong>" + "x" * 3000 + "</strong>", 2000)
    assert out == "x" * 2000
    assert len(clean_inline("&" * 1000, 2000)) <= 2000
