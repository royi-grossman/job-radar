from job_radar.feeds.text import html_to_text


def test_strips_tags() -> None:
    assert html_to_text("<p>Hello <b>world</b></p>") == "Hello world"


def test_unescapes_entities() -> None:
    assert html_to_text("R&amp;D &lt;team&gt; &quot;ok&quot;") == 'R&D <team> "ok"'


def test_br_and_li_become_newlines() -> None:
    assert html_to_text("one<br>two<ul><li>a</li><li>b</li></ul>") == "one\ntwo\na\nb"


def test_nested_html() -> None:
    html = "<div><h2>Role</h2><div><p>Build <i>things</i></p></div></div>"
    assert html_to_text(html) == "Role\nBuild things"


def test_collapses_whitespace() -> None:
    assert html_to_text("<p>  a \t  b  </p>\n\n\n<p>c&nbsp;&nbsp;d</p>") == "a b\nc d"


def test_ignores_script_and_style() -> None:
    assert html_to_text("<style>p{}</style>hi<script>x()</script>") == "hi"


def test_empty() -> None:
    assert html_to_text("") == ""
    assert html_to_text("   ") == ""
