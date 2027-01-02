"""Turn business documents into one reviewable text form, then into named sections.

This module has no package imports so that PDF parsing can run in an isolated child process.
"""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
import zipfile

# Raise this when output can change. Cached text from an older parser is then discarded.
REVISION = 1
CONVERTED = {".html", ".htm", ".docx", ".pdf"}
MAX_BYTES = 8_000_000
MAX_TEXT = 120_000
MAX_XML = 40_000_000
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
BLOCK = {"p", "div", "section", "article", "main", "header", "footer", "aside", "figure", "figcaption",
         "dl", "dt", "dd", "address", "fieldset", "form", "ac:rich-text-body",
         "ac:layout", "ac:layout-section", "ac:layout-cell"}
SKIP = {"script", "style", "head", "template", "noscript", "ac:task-id", "ac:placeholder", "ac:emoticon"}
PARAMETERS = {("status", "title"), ("panel", "title"), ("expand", "title"), ("info", "title"),
              ("note", "title"), ("warning", "title"), ("tip", "title"), ("jira", "key")}


def squeeze(text):
    """Collapse layout whitespace. Explicit breaks arrive as vertical tabs."""
    lines = re.sub(r"[^\S\x0b]+", " ", text).split("\x0b")
    return "\n".join(x.strip() for x in lines).strip("\n")


def shield(text):
    """Keep ordinary text from being read back as a heading or code fence."""
    return re.sub(r"(?m)^( {0,3})(#{1,6}\s|```|~~~)", r"\1\\\2", text)


def address(url):
    """Keep a readable link target without credentials, queries or fragments."""
    try:
        parts = urlsplit(url or "")
        if parts.scheme in ("http", "https") and parts.hostname:
            return f"{parts.scheme}://{parts.hostname}{parts.path}"
    except ValueError:
        pass
    return ""


class Page:
    """Ordered blocks plus notes about anything a reviewer would otherwise miss."""
    def __init__(self):
        self.blocks, self.counts, self.extra, self.links = [], Counter(), [], []

    def add(self, kind, text):
        if text.strip():
            self.blocks.append((kind, text))

    def heading(self, level, text):
        self.add("heading", "#"*min(max(level, 1), 6) + " " + " ".join(text.split()) if text.strip() else "")

    def paragraph(self, text, prefix=""):
        text = shield(squeeze(text))
        self.add("quote" if prefix else "text", "\n".join(prefix + x for x in text.split("\n")) if text else "")

    def item(self, text, depth, marker="-"):
        text = squeeze(text)
        pad = "  "*depth
        self.add("item", pad + marker + " " + text.replace("\n", "\n" + pad + "  ") if text else "")

    def code(self, text, language=""):
        text = text.strip("\n")
        fence = "`"*max(3, 1+max(map(len, re.findall("`+", text)), default=0))
        self.add("code", f"{fence}{language}\n{text}\n{fence}" if text.strip() else "")

    def table(self, rows):
        """Each row is a list of (text, columns, rows). Spanned values are repeated in every cell."""
        grid, carry, total = [], {}, 0
        for row in rows[:5000]:
            line, pending = [], list(row)
            while (pending or len(line) in carry) and len(line) < 100:
                at = len(line)
                if at in carry:
                    text, left = carry.pop(at)
                    if left > 1:
                        carry[at] = (text, left-1)
                    line.append(text)
                    continue
                text, wide, tall = pending.pop(0)
                text = " ".join(text.replace("\x0b", " ").split()).replace("|", "\\|")
                for offset in range(min(max(wide, 1), 100)):
                    line.append(text)
                    if tall > 1:
                        carry[at+offset] = (text, min(tall, 5000)-1)
            total += sum(map(len, line))
            if total > 1_000_000:
                raise ValueError("Oversize table")
            if any(line):
                grid.append(line)
        if grid:
            width = max(map(len, grid))
            lines = ["| " + " | ".join(r + [""]*(width-len(r))) + " |" for r in grid]
            lines.insert(1, "|" + " --- |"*width)
            self.add("table", "\n".join(lines))

    def text(self):
        out, before = "", None
        for kind, text in self.blocks:
            out += ("\n" if kind == before == "item" else "\n\n" if out else "") + text
            before = kind
        return out

    def notes(self):
        names = {"struck": "{} struck-through passage(s) left out", "hidden": "{} hidden passage(s) left out",
                 "image": "{} image(s) not read", "comment": "{} comment(s) left out",
                 "deleted": "{} tracked deletion(s) left out"}
        return [names[k].format(n) for k, n in sorted(self.counts.items()) if n] + self.extra


class Html(HTMLParser):
    """HTML and Confluence storage format."""
    def __init__(self):
        super().__init__()
        self.page, self.buffer, self.stack = Page(), [], []
        self.skip = self.struck = self.hidden = self.quote = self.pre = self.nested = 0
        self.lists, self.macros, self.rows, self.cell = [], [], None, None
        self.marker = self.level = None

    def put(self, text):
        (self.buffer if self.cell is None else self.cell[0]).append(text)

    def flush(self):
        text = "".join(self.buffer)
        self.buffer = []
        if not text.strip():
            return
        if self.level:
            self.page.heading(self.level, text)
        elif self.marker is not None:
            self.page.item(text, max(len(self.lists)-1, 0), self.marker)
            self.marker = None
        elif self.lists:
            self.page.item(text, len(self.lists), "")
        else:
            self.page.paragraph(text, "> "*self.quote)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        style = re.sub(r"\s", "", a.get("style", "").lower())
        macro = self.macros[-1] if self.macros else ""
        flag = None
        if tag in SKIP or (tag == "ac:parameter" and (macro, a.get("ac:name")) not in PARAMETERS):
            flag = "skip"
        elif "hidden" in a or "display:none" in style or "visibility:hidden" in style:
            flag = "hidden"
        elif tag in ("s", "del", "strike") or "line-through" in style:
            flag = "struck"
        if tag == "img" or tag == "ac:image":
            if not (self.skip or self.hidden or self.struck):
                self.page.counts["image"] += 1
                if a.get("alt"):
                    self.put(" [image: " + a["alt"] + "] ")
        if tag in VOID:
            if tag == "br":
                self.put("\n" if self.pre else "\x0b")
            return
        if flag:
            setattr(self, flag, getattr(self, flag)+1)
        target = address(a.get("href")) if tag == "a" else a.get("datetime", "") if tag == "time" else ""
        # HTML lets authors omit these end tags.
        if tag in ("li", "ac:task"):
            self.imply(("li", "ac:task"), ("ul", "ol", "ac:task-list", "table"))
        elif tag in ("td", "th", "tr"):
            self.imply(("td", "th", "tr") if tag == "tr" else ("td", "th"), ("table",))
        elif tag in BLOCK or tag in ("ul", "ol", "table", "pre") or re.fullmatch("h[1-6]", tag):
            self.imply(("p",), ("li", "td", "th", "div", "table"))
        if len(self.stack) >= 1000:
            raise ValueError("Document is nested too deeply")
        linked = re.search(r"/wiki/(?:spaces/[^/]+/)?pages/(\d+)", target) if tag == "a" else None
        if linked:
            self.page.links.append(("page", linked[1], ""))
        buffer = self.buffer if self.cell is None else self.cell[0]
        self.stack.append([tag, flag, buffer, len(buffer), target])
        if self.skip:
            return
        if tag == "table":
            if self.rows is None:
                self.flush()
                self.rows = []
            else:
                self.nested += 1
        elif self.rows is not None:
            if tag == "tr" and not self.nested:
                self.close_cell()
                self.rows.append([])
            elif tag in ("td", "th") and not self.nested:
                self.close_cell()
                if not self.rows:
                    self.rows.append([])
                span = [int(a[k]) if a.get(k, "").isdigit() else 1 for k in ("colspan", "rowspan")]
                self.cell = ([], *span)
                self.stack[-1][2:4] = self.cell[0], 0
            elif tag == "li":
                self.put(" - ")
            elif tag in BLOCK or tag in ("td", "th", "tr", "pre"):
                self.put(" ")
        elif tag in ("pre", "ac:plain-text-body"):
            self.flush()
            self.pre += 1
        elif re.fullmatch("h[1-6]", tag):
            self.flush()
            self.level = int(tag[1])
        elif tag in ("ul", "ol", "ac:task-list"):
            self.flush()
            self.lists.append([tag == "ol", 0])
        elif tag in ("li", "ac:task"):
            self.flush()
            if not self.lists:
                self.lists.append([False, 0])
                self.stack[-1][4] = "implied"
            self.lists[-1][1] += 1
            self.marker = f"{self.lists[-1][1]}." if self.lists[-1][0] else "-"
        elif tag == "blockquote":
            self.flush()
            self.quote += 1
        elif tag in BLOCK:
            self.flush()
        if tag == "ac:structured-macro":
            self.macros.append(a.get("ac:name", ""))
        elif tag in ("ri:page", "ri:attachment"):
            title = a.get("ri:content-title") or a.get("ri:filename") or ""
            if a.get("ri:content-title"):
                self.page.links.append(("title", a["ri:content-title"], a.get("ri:space-key", "")))
            for entry in reversed(self.stack):
                if entry[0] == "ac:link":
                    entry[4] = title
                    break

    def imply(self, tags, stops):
        for depth in range(len(self.stack)-1, -1, -1):
            name = self.stack[depth][0]
            if name in stops:
                return
            if name in tags:
                while len(self.stack) > depth:
                    self.handle_endtag(self.stack[-1][0])
                return

    def close_cell(self):
        if self.cell is not None and self.rows:
            self.rows[-1].append(("".join(self.cell[0]), *self.cell[1:]))
        self.cell = None

    def handle_endtag(self, tag):
        if not any(entry[0] == tag for entry in self.stack):
            return
        while self.stack:
            name, flag, buffer, start, target = self.stack.pop()
            self.leave(name, buffer, start, target)
            if flag:
                setattr(self, flag, getattr(self, flag)-1)
            if name == tag:
                break

    def leave(self, tag, buffer, start, target):
        if tag == "ac:structured-macro" and self.macros:
            self.macros.pop()
        if self.skip:
            return
        if target and tag in ("a", "time", "ac:link") and not (self.hidden or self.struck):
            shown = " ".join("".join(buffer[start:]).split())
            if not shown:
                buffer.append(target)
            elif tag != "time" and shown != target:
                buffer.append(f" ({target})")
        if tag == "ac:task-status":
            done = "".join(buffer[start:]).strip() == "complete"
            buffer[start:] = ["[x] " if done else "[ ] "]
        elif tag == "table":
            if self.nested:
                self.nested -= 1
            elif self.rows is not None:
                self.close_cell()
                rows, self.rows = self.rows, None
                self.page.table(rows)
        elif self.rows is not None:
            if tag in ("td", "th") and not self.nested:
                self.close_cell()
            elif tag in BLOCK or tag in ("li", "td", "th"):
                self.put(" ")
        elif tag in ("pre", "ac:plain-text-body"):
            self.pre = max(self.pre-1, 0)
            if not self.pre:
                self.page.code("".join(self.buffer))
                self.buffer = []
        elif re.fullmatch("h[1-6]", tag):
            self.flush()
            self.level = None
        elif tag in ("ul", "ol", "ac:task-list"):
            self.flush()
            if self.lists:
                self.lists.pop()
        elif tag in ("li", "ac:task"):
            self.flush()
            self.marker = None
            if target == "implied" and self.lists:
                self.lists.pop()
        elif tag == "blockquote":
            self.flush()
            self.quote = max(self.quote-1, 0)
        elif tag in BLOCK:
            self.flush()

    def handle_data(self, data):
        if self.skip:
            return
        if self.hidden or self.struck:
            if data.strip():
                self.page.counts["hidden" if self.hidden else "struck"] += 1
            return
        self.put(data)


def from_html(html):
    # CDATA holds Confluence code. Escape it first because HTML parsers treat it as a comment.
    html = re.sub(r"<!\[CDATA\[(.*?)\]\]>", lambda m: escape(m[1], quote=False), html or "", flags=re.S)
    parser = Html()
    parser.feed(html)
    parser.close()
    while parser.stack:
        parser.handle_endtag(parser.stack[-1][0])
    parser.flush()
    return parser.page


def from_adf(document):
    """Atlassian Document Format used by Jira."""
    page = Page()

    def inline(node, depth):
        if isinstance(node, str):
            return node
        if not isinstance(node, dict) or depth > 100:
            return ""
        kind, a = node.get("type"), node.get("attrs") or {}
        if isinstance(node.get("text"), str) and kind in (None, "text"):
            marks = {m.get("type"): m.get("attrs") or {} for m in node.get("marks") or []}
            if "strike" in marks:
                page.counts["struck"] += 1
                return ""
            target = address(marks.get("link", {}).get("href"))
            return node["text"] + (f" ({target})" if target and target != node["text"] else "")
        if kind == "hardBreak":
            return "\x0b"
        if kind == "date":
            try:
                return datetime.fromtimestamp(int(a["timestamp"])/1000, timezone.utc).date().isoformat()
            except (KeyError, TypeError, ValueError, OverflowError, OSError):
                page.extra.append("A date could not be read")
                return "[unreadable date]"
        if kind in ("status", "mention", "emoji"):
            return str(a.get("text") or a.get("shortName") or "")
        if kind in ("inlineCard", "blockCard", "embedCard"):
            return address(a.get("url"))
        if kind in ("media", "mediaInline"):
            page.counts["image"] += 1
            return f"[image: {a['alt']}]" if a.get("alt") else ""
        return "".join(inline(x, depth+1) for x in node.get("content") or [])

    def many(nodes, depth, level, prefix):
        for node in nodes or []:
            block(node, depth+1, level, prefix)

    def block(node, depth=0, level=0, prefix=""):
        if not isinstance(node, dict) or depth > 100:
            return
        kind, a, children = node.get("type"), node.get("attrs") or {}, node.get("content") or []
        if kind == "heading":
            page.heading(int(a.get("level", 1)), inline(node, depth))
        elif kind == "codeBlock":
            page.code("".join(inline(x, depth) for x in children), str(a.get("language") or ""))
        elif kind in ("bulletList", "orderedList", "taskList", "decisionList"):
            for n, child in enumerate(children, int(a.get("order") or 1)):
                if child.get("type") == kind:
                    block(child, depth+1, level+1, prefix)
                    continue
                marker = f"{n}." if kind == "orderedList" else "-"
                parts = child.get("content") or []
                box = {"DONE": "[x] ", "TODO": "[ ] "}.get((child.get("attrs") or {}).get("state"), "")
                if child.get("type") in ("taskItem", "decisionItem"):
                    page.item(box + "".join(inline(x, depth) for x in parts), level, marker)
                    continue
                first = True
                for part in parts:
                    if part.get("type") == "paragraph":
                        page.item(inline(part, depth), level if first else level+1, marker if first else "")
                        first = False
                    else:
                        block(part, depth+1, level+1, prefix)
        elif kind == "table":
            rows = []
            for row in children:
                rows.append([("\x0b".join(inline(x, depth) for x in cell.get("content") or []),
                              int((cell.get("attrs") or {}).get("colspan") or 1),
                              int((cell.get("attrs") or {}).get("rowspan") or 1))
                             for cell in row.get("content") or []])
            page.table(rows)
        elif kind == "blockquote":
            many(children, depth, level, prefix + "> ")
        elif kind in ("expand", "nestedExpand", "panel"):
            page.paragraph(str(a.get("title") or ""), prefix)
            many(children, depth, level, prefix)
        elif kind == "paragraph" or "text" in node or not any(isinstance(x, dict) and "content" in x for x in children):
            page.paragraph(inline(node, depth), prefix)
        else:
            many(children, depth, level, prefix)

    if isinstance(document, str):
        page.paragraph(document)
    else:
        block(document)
    return page


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def from_docx(raw):
    page = Page()
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ValueError("Unreadable Word document") from None

    def part(name):
        try:
            info = archive.getinfo(name)
        except KeyError:
            return None
        if info.file_size > MAX_XML:
            raise ValueError("Oversize Word document")
        data = archive.read(info)
        if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
            raise ValueError("Unsupported markup in Word document")
        try:
            return ET.fromstring(data)
        except ET.ParseError:
            raise ValueError("Unreadable Word document") from None

    def on(properties, *names):
        for name in names:
            found = properties.find(W+name) if properties is not None else None
            if found is not None and found.get(W+"val", "true") not in ("0", "false", "off"):
                return True
        return False

    headings = {}
    styles = part("word/styles.xml")
    for style in styles.iter(W+"style") if styles is not None else ():
        name = style.find(W+"name")
        match = re.fullmatch(r"(?i)heading ([1-9])|(title)", name.get(W+"val", "") if name is not None else "")
        outline = style.find(f"{W}pPr/{W}outlineLvl")
        if match:
            headings[style.get(W+"styleId")] = 1 if match[2] else int(match[1])
        elif outline is not None and outline.get(W+"val", "9").isdigit() and int(outline.get(W+"val")) < 6:
            headings[style.get(W+"styleId")] = int(outline.get(W+"val"))+1

    def words(element):
        out = []
        for child in element:
            tag = child.tag
            if tag in (W+"del", W+"moveFrom"):
                page.counts["deleted"] += 1
            elif tag.endswith("}Fallback") or tag == W+"pPr":
                continue
            elif tag == W+"r":
                style = child.find(W+"rPr")
                if on(style, "strike", "dstrike", "vanish"):
                    if any((t.text or "").strip() for t in child.iter(W+"t")):
                        page.counts["hidden" if on(style, "vanish") else "struck"] += 1
                    continue
                out.append(words(child))
            elif tag == W+"t":
                out.append(child.text or "")
            elif tag in (W+"tab", W+"br", W+"cr"):
                out.append(" " if tag == W+"tab" else "\x0b")
            elif tag == W+"noBreakHyphen":
                out.append("-")
            elif tag == W+"footnoteReference":
                out.append(f"[^{child.get(W+'id')}]")
            elif tag == W+"commentReference":
                page.counts["comment"] += 1
            elif tag == W+"drawing":
                page.counts["image"] += 1
                out.append(words(child))
            else:
                out.append(words(child))
        return "".join(out)

    def table(element):
        rows, above = [], {}
        for row in element.findall(W+"tr"):
            if row.find(f"{W}trPr/{W}del") is not None:
                page.counts["deleted"] += 1
                continue
            line, at = [], 0
            for cell in row.findall(W+"tc"):
                style = cell.find(W+"tcPr")
                span = style.find(W+"gridSpan") if style is not None else None
                wide = int(span.get(W+"val", "1")) if span is not None else 1
                merge = style.find(W+"vMerge") if style is not None else None
                text = "\x0b".join(words(p) for p in cell.iter(W+"p"))
                if merge is not None and merge.get(W+"val") != "restart":
                    text = above.get(at, "")
                above[at] = text
                line.append((text, wide, 1))
                at += wide
            rows.append(line)
        page.table(rows)

    def body(element):
        for child in element:
            if child.tag == W+"p":
                style = child.find(W+"pPr")
                name = style.find(W+"pStyle") if style is not None else None
                numbered = style.find(W+"numPr") if style is not None else None
                level = headings.get(name.get(W+"val")) if name is not None else None
                text = words(child)
                if level:
                    page.heading(level, text)
                elif numbered is not None:
                    depth = numbered.find(W+"ilvl")
                    page.item(text, int(depth.get(W+"val", "0")) if depth is not None else 0)
                else:
                    page.paragraph(text)
            elif child.tag == W+"tbl":
                table(child)
            elif child.tag in (W+"sdt", W+"sdtContent", W+"ins"):
                body(child)

    root = part("word/document.xml")
    if root is None or root.find(W+"body") is None:
        raise ValueError("Unreadable Word document")
    try:
        body(root.find(W+"body"))
        notes = part("word/footnotes.xml")
        for note in notes.iter(W+"footnote") if notes is not None else ():
            if note.get(W+"type") is None:
                page.paragraph(f"[^{note.get(W+'id')}]: " + " ".join(words(p).strip() for p in note.iter(W+"p")))
    except RecursionError:
        raise ValueError("Document is nested too deeply") from None
    return page


def pdf_pages(raw):
    """Runs in the child process only."""
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("Encrypted PDF")
    pages, sizes, amount = [], [], Counter()
    for p in reader.pages:
        lines = {}

        def seen(text, cm, tm, font, size):
            # A PDF has no headings. Larger type on a line of its own is the closest sign of one.
            if text.strip():
                size = round(abs(size*(tm[3] or tm[1] or 1)*(cm[3] or cm[1] or 1)), 1)
                y = round(tm[5]*(cm[3] or 1)+cm[5])
                held = lines.setdefault(y, [[], size, size])
                held[0].append(text)
                held[1], held[2] = min(held[1], size), max(held[2], size)
                amount[size] += len(text.strip())
        pages.append(p.extract_text(visitor_text=seen) or "")
        sizes.append({"".join("".join(t).split()): low for t, low, high in lines.values() if low == high})
    body = amount.most_common(1)[0][0] if amount else 0
    large = sorted({s for page in sizes for text, s in page.items() if s >= body*1.12 and 2 < len(text) <= 120 and not text.endswith((".", ",", ";"))}, reverse=True)[:5]
    marked = []
    for text, found in zip(pages, sizes):
        marked.append([[large.index(s)+1 if (s := found.get("".join(line.split()))) in large and 2 < len("".join(line.split())) <= 120 and not line.strip()[0].islower() and not line.strip().endswith((".", ",", ";")) else 0, line]
                       for line in text.split("\n")])
        # A title may wrap once. Three lines in a row are an introduction in large type.
        rows, k = marked[-1], 0
        while k < len(rows):
            end = k+1
            while rows[k][0] and end < len(rows) and rows[end][0] == rows[k][0]:
                end += 1
            if end-k > 2:
                for row in rows[k:end]:
                    row[0] = 0
            elif end-k == 2:
                one, two = rows[k][1].strip(), rows[k+1][1].strip()
                rows[k:end] = [[rows[k][0], one if one == two else one+" "+two]]
                end -= 1
            k = end
    # When most of the text is "large", size says nothing about headings.
    if sum(len(line) for page in marked for level, line in page if level) > .3*sum(len(line) for page in marked for _, line in page):
        marked = [[[0, line] for _, line in page] for page in marked]
    return marked


def from_pdf(raw):
    """Parse untrusted PDFs in a separate interpreter with time and memory limits."""
    try:
        done = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve())], input=raw,
                              capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise ValueError("PDF took too long to read") from None
    try:
        reply = json.loads(done.stdout)
    except ValueError:
        reply = {"error": "Unreadable PDF"}
    if "error" in reply:
        raise ValueError(reply["error"])
    page, pages = Page(), reply["pages"]
    page.extra.append("PDF text cannot show strikethrough or hidden text. Compare it with the original before approval")
    empty = [n for n, rows in enumerate(pages, 1) if not any(line.strip() for _, line in rows)]
    titled = any(level for rows in pages for level, _ in rows)
    if len(empty) == len(pages):
        raise ValueError("This PDF has no text layer. Run OCR first, then add it again.")
    for n, rows in enumerate(pages, 1):
        if len(pages) > 1 and not titled:
            page.heading(1, f"Page {n}")
        block = []
        for level, line in [*rows, [0, ""]]:
            if level or not line.strip():
                if block:
                    page.paragraph("\x0b".join(block))
                block = []
            if level:
                page.heading(level, line.strip())
            elif line.strip():
                block.append(line)
    if empty:
        page.extra.append("No text on page(s) " + ", ".join(map(str, empty)) + ". Run OCR before relying on this file.")
    return page


def convert(name, raw):
    """Return text and notes for a local file in a converted format."""
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversize document")
    suffix = Path(name).suffix.lower()
    if suffix in (".html", ".htm"):
        page = from_html(raw.decode("utf-8", errors="replace"))
    elif suffix == ".docx":
        page = from_docx(raw)
    elif suffix == ".pdf":
        page = from_pdf(raw)
    else:
        raise ValueError("Unsupported document format")
    text = page.text()
    if not text.strip():
        raise ValueError("No readable text in document")
    if len(text) > MAX_TEXT:
        raise ValueError("Document text exceeds 120,000 characters. Split it first.")
    return text, page.notes()


def sections(text):
    """Split text at Markdown headings. A section's digest covers its subsections."""
    lines = text.split("\n")
    marks, trail, fence, used = [(0, 0, "")], [], None, Counter({"": 1})
    for n, line in enumerate(lines):
        tick = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line)
        if fence:
            if tick and tick[1][0] == fence[0] and len(tick[1]) >= len(fence) and not tick[2].strip():
                fence = None
            continue
        if tick:
            fence = tick[1]
            continue
        match = re.match(r" {0,3}(#{1,6})(?=[ \t])", line)
        title = line[match.end():].strip() if match else ""
        closing = title.rstrip("#")
        if closing != title and (not closing or closing[-1] in " \t"):
            title = closing.rstrip()
        if not title:
            continue
        level = len(match[1])
        trail = [x for x in trail if x[0] < level] + [(level, title)]
        path = " > ".join(x[1] for x in trail)
        used[path] += 1
        marks.append((n, level, path if used[path] == 1 else f"{path} [{used[path]}]"))
    found = []
    for i, (start, level, path) in enumerate(marks):
        stop = marks[i+1][0] if i+1 < len(marks) else len(lines)
        last = i
        while level and last+1 < len(marks) and marks[last+1][1] > level:
            last += 1
        end = marks[last+1][0] if last+1 < len(marks) else len(lines)
        whole = "\n".join(lines[start:end]).rstrip()
        if not path and not whole.strip():
            continue
        found.append(dict(path=path, level=level, line=start+1, last=last, ordinal=i, size=len(whole),
                          sha=sha256(whole.encode()).hexdigest(), body="\n".join(lines[start:stop])))
    return found


if __name__ == "__main__":
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (50, 50))
        resource.setrlimit(resource.RLIMIT_AS, (1_500_000_000, 1_500_000_000))
    except (ImportError, ValueError, OSError):
        pass
    try:
        answer = {"pages": pdf_pages(sys.stdin.buffer.read())}
    except ImportError:
        answer = {"error": "PDF support is not installed. Run install.py again, or install the files extra"}
    except Exception as error:
        answer = {"error": "Encrypted PDF" if "ncrypt" in str(error) else "Unreadable PDF"}
    sys.stdout.write(json.dumps(answer))
