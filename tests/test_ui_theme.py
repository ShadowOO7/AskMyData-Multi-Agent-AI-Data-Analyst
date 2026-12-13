"""The design module: every dynamic string is escaped, and the theme can never hide its own content."""

import re

from app import ui_theme as ui

XSS = '<script>alert(1)</script><img src=x onerror=alert(2)>"\''


def test_answer_card_escapes_everything_that_comes_from_users_files_or_models():
    h = ui.answer_card_html(XSS, XSS + "\n\n" + XSS, "done", 1, XSS, narration_warning=XSS)
    assert "<script" not in h and "onerror=alert" not in h.replace("&", "") or "&lt;img" in h
    assert "<script>" not in h and "<img src=x" not in h and "&lt;script&gt;" in h


def test_every_other_builder_escapes_too():
    for h in (ui.empty_state_html(XSS, XSS), ui.notice_html("error", XSS, XSS), ui.small_html(XSS), ui.side_title_html(XSS),
              ui.schema_html([{"name": XSS, "kind": XSS}])):
        assert "<script>" not in h and "<img src=x" not in h


def test_chart_data_must_be_base64_or_it_is_dropped():
    assert 'src="data:image/png;base64,AAAA' in ui.answer_card_html("q", "a", "done", 1, "d", chart_b64="AAAA")
    for evil in ('" onerror="x', "AAAA\"><script>", "javascript:alert(1)"):
        assert "<img" not in ui.answer_card_html("q", "a", "done", 1, "d", chart_b64=evil)


def test_theme_never_hides_markup_we_generate():
    """Regression: the rule that hides Streamlit's own <footer> also hid the stamp row, which was a <footer>."""
    card = ui.answer_card_html("q", "a", "done", 2, "d", chart_b64="AAAA", narration_warning="w")
    tags = set(re.findall(r"<([a-z0-9]+)", card + ui.hero_html() + ui.notice_html("info", "t", "b") + ui.empty_state_html("t", "b")))
    hidden = re.search(r"#MainMenu,([^{]+)\{display:none", ui.THEME_CSS).group(1).split(",")
    hidden_tags = {h.strip() for h in hidden if re.fullmatch(r"[a-z]+", h.strip())}
    assert hidden_tags and not (tags & hidden_tags), f"theme hides tags we use: {tags & hidden_tags}"
    assert 'class="dp-stamp"' in card and 'class="dp-meta"' in card


def test_product_name_and_copy():
    assert "SQL for Everybody" in ui.hero_html() and ui.PRODUCT_NAME == "SQL for Everybody"
    assert "chart" in ui.hero_html().lower() and "never changed" in ui.hero_html()


def test_stamp_states():
    assert "Checked<" in ui.stamp_html("done", 1, False) and "1 attempt, read-only" in ui.stamp_html("done", 1, False)
    assert "Checked after a retry" in ui.stamp_html("done", 2, True) and "2 attempts" in ui.stamp_html("done", 2, True)
    no = ui.stamp_html("rejected", 1, False)
    assert "dp-stamp--no" in no and "Couldn't answer" in no and "nothing was invented" in no


def test_chart_offer_wording():
    assert "bar chart" in ui.chart_offer_html("bar") and "Would you like to see it?" in ui.chart_offer_html("bar")
    assert "line chart of the trend" in ui.chart_offer_html("line")


def test_paragraphs_and_line_breaks():
    assert ui.paragraphs_html("one\n\ntwo\nthree") == "<p>one</p><p>two<br>three</p>" and ui.paragraphs_html("") == "<p></p>"


def test_graph_paper_and_palette_are_in_the_theme():
    css = ui.THEME_CSS
    for token in ("--paper:#EADFC6", "--orange:#E8590C", "--orange-deep:#B3410A", "background-size:120px 120px,120px 120px,24px 24px,24px 24px",
                  "prefers-reduced-motion", ":focus-visible"):
        assert token in css
    assert css.count("linear-gradient") >= 4 and "box-shadow:5px 5px 0 var(--ink)" in css
