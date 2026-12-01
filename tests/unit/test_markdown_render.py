from __future__ import annotations

from app.markdown_render import render_markdown, render_markdown_highlighted


def test_renders_headings_lists_and_emphasis():
    html = str(render_markdown("## 小结\n\n**加粗**\n\n- 第一条\n- 第二条"))
    assert "<h2>小结</h2>" in html
    assert "<strong>加粗</strong>" in html
    assert "<ul>" in html and "<li>第一条</li>" in html


def test_renders_fenced_code_and_tables():
    html = str(
        render_markdown(
            "```python\nprint('hi')\n```\n\n| 列 | 说明 |\n| --- | --- |\n| a | b |"
        )
    )
    assert "<pre><code" in html
    assert "print(&#x27;hi&#x27;)" in html or "print('hi')" in html
    assert "<table>" in html and "<th>列</th>" in html


def test_single_newlines_become_line_breaks():
    html = str(render_markdown("第一行\n第二行"))
    assert "<br" in html


def test_raw_html_is_escaped_not_executed():
    html = str(render_markdown('<script>alert("x")</script>\n\n<b>粗</b>'))
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "<b>粗</b>" not in html


def test_javascript_links_are_not_emitted():
    html = str(render_markdown("[点我](javascript:alert(1))"))
    # markdown-it 拒绝该协议：不会生成 <a>，只把原文当普通文本
    assert "<a " not in html
    assert 'href="javascript:' not in html.lower()


def test_external_links_open_safely():
    html = str(render_markdown("[文档](https://example.com/a?b=1)"))
    assert 'href="https://example.com/a?b=1"' in html
    assert 'target="_blank"' in html
    assert "noopener" in html and "noreferrer" in html


def test_empty_content_renders_nothing():
    assert str(render_markdown(None)) == ""
    assert str(render_markdown("   \n  ")) == ""


def test_highlight_only_touches_text_nodes():
    keyword = "隔离级别"
    html = str(
        render_markdown_highlighted(
            "**隔离级别** 共四种，见 `隔离级别` 表。",
            keyword,
        )
    )
    assert "<mark>隔离级别</mark>" in html
    # 标签本身不能被插入 mark
    assert "<mark>" in html
    assert "&lt;mark" not in html
    # 属性/标签名没有被破坏
    assert "<strong>" in html and "<code>" in html


def test_highlight_escapes_keyword_before_matching():
    html = str(render_markdown_highlighted("使用 a < b 比较", "<"))
    assert "&lt;" in html
    assert "<mark>&lt;</mark>" in html
