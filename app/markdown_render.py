"""AI 生成内容与会话正文的 Markdown 渲染。

导入的聊天记录和模型输出都是 Markdown 片段。这里统一渲染成 HTML，
并保持两条硬性约束：

1. 不执行原始 HTML：``html=False``，正文里的 ``<script>`` 只会以文本显示；
2. 链接不逃逸：``javascript:`` 等协议被 markdown-it 拦截，外链统一
   ``target="_blank" rel="noopener noreferrer nofollow"``。
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from markdown_it import MarkdownIt
from markupsafe import Markup, escape

_md = MarkdownIt("commonmark", {"html": False, "breaks": True})
_md.enable(["table", "strikethrough"])


def _render_link_open(self, tokens, idx, options, env):
    tokens[idx].attrSet("target", "_blank")
    tokens[idx].attrSet("rel", "noopener noreferrer nofollow")
    return self.renderToken(tokens, idx, options, env)


_md.add_render_rule("link_open", _render_link_open)

_TAG_SPLIT = re.compile(r"(<[^>]*>)")


@lru_cache(maxsize=1024)
def _render(text: str) -> str:
    return _md.render(text)


def render_markdown(text: Any) -> Markup:
    """把 Markdown 渲染成安全的 HTML；空内容返回空片段。"""
    if text is None:
        return Markup("")
    value = str(text)
    if not value.strip():
        return Markup("")
    return Markup(_render(value))


def _highlight_text(text: str, needle: str) -> str:
    lowered = text.lower()
    target = needle.lower()
    if not target or target not in lowered:
        return text
    out: list[str] = []
    start = 0
    while True:
        pos = lowered.find(target, start)
        if pos < 0:
            out.append(text[start:])
            break
        out.append(text[start:pos])
        out.append(f"<mark>{text[pos : pos + len(needle)]}</mark>")
        start = pos + len(needle)
    return "".join(out)


def render_markdown_highlighted(text: Any, keyword: str | None = None) -> Markup:
    """渲染 Markdown，并在文本节点内高亮关键词（不触碰标签与属性）。"""
    html = str(render_markdown(text))
    if not keyword or not keyword.strip():
        return Markup(html)
    needle = str(escape(keyword.strip()))
    parts = _TAG_SPLIT.split(html)
    for index, part in enumerate(parts):
        if part.startswith("<") and part.endswith(">"):
            continue
        parts[index] = _highlight_text(part, needle)
    return Markup("".join(parts))
