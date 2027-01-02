import io
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from agentnet import connectors, documents
from agentnet.cli import main
from agentnet.dashboard import approve, reviews
from agentnet.engine import Engine
from agentnet.features import canonical, digest
from agentnet.intake import add, listing
from agentnet.store import config, connect, state, sync

try:
    import pypdf
except ImportError:
    pypdf = None

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STORAGE = """<h1>Express</h1><p>Alert at <s>60</s> 45 minutes from <time datetime="2026-01-01" />.</p>
<table><tbody><tr><th>Tier</th><th>Minutes</th></tr><tr><td>Express</td><td>45</td></tr></tbody></table>"""
MARKDOWN = """# Express

Alert at 45 minutes from 2026-01-01.

| Tier | Minutes |
| --- | --- |
| Express | 45 |"""


def word(body, styles="", extra=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
        z.writestr("word/styles.xml", f'<w:styles xmlns:w="{W}"><w:style w:styleId="H1"><w:name w:val="heading 1"/>'
                                      f'</w:style>{styles}</w:styles>')
        for name, text in (extra or {}).items():
            z.writestr(name, text)
    return out.getvalue()


def p(text, style="", run=""):
    return (f'<w:p><w:pPr>{style}</w:pPr><w:r><w:rPr>{run}</w:rPr><w:t xml:space="preserve">{text}</w:t></w:r></w:p>')


def pdf(*pages):
    """A minimal PDF with one Helvetica text line per list entry."""
    objects = ["<</Type/Catalog/Pages 2 0 R>>", None, "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    kids = []
    for lines in pages:
        stream = "BT /F1 12 Tf 14 TL 72 720 Td " + " ".join(f"({x}) Tj T*" for x in lines) + " ET"
        objects.append(f"<</Length {len(stream)}>>stream\n{stream}\nendstream")
        objects.append(f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>"
                       f"/Contents {len(objects)} 0 R>>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<</Type/Pages/Kids[{' '.join(kids)}]/Count {len(kids)}>>"
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj{body}endobj\n".encode()
    start = len(out)
    out += f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{x:010} 00000 n \n".encode() for x in offsets)
    return out + f"trailer<</Size {len(objects)+1}/Root 1 0 R>>\nstartxref\n{start}\n%%EOF".encode()


class TestFormats(unittest.TestCase):
    def test_same_policy_in_every_structured_format(self):
        cell = lambda text: f"<w:tc>{p(text)}</w:tc>"
        row = lambda *cells: "<w:tr>" + "".join(map(cell, cells)) + "</w:tr>"
        docx = word(p("Express", '<w:pStyle w:val="H1"/>') +
                    f'<w:p><w:r><w:t xml:space="preserve">Alert at </w:t></w:r><w:r><w:rPr><w:strike/></w:rPr><w:t>60</w:t></w:r>'
                    '<w:r><w:t xml:space="preserve"> 45 minutes from 2026-01-01.</w:t></w:r></w:p>' +
                    "<w:tbl>" + row("Tier", "Minutes") + row("Express", "45") + "</w:tbl>")
        text = lambda value, *marks: dict(type="text", text=value, marks=[dict(type=m) for m in marks])
        block = lambda kind, *content, **attrs: dict(type=kind, content=list(content), attrs=attrs)
        cells = lambda kind, *values: block("tableRow", *(block(kind, block("paragraph", text(v))) for v in values))
        adf = block("doc", block("heading", text("Express"), level=1),
                    block("paragraph", text("Alert at "), text("60", "strike"), text(" 45 minutes from "),
                          dict(type="date", attrs=dict(timestamp="1767225600000")), text(".")),
                    block("table", cells("tableHeader", "Tier", "Minutes"), cells("tableCell", "Express", "45")))
        results = dict(storage=documents.from_html(STORAGE), html=None, docx=None, adf=documents.from_adf(adf))
        for name, page in results.items():
            with self.subTest(name):
                if page is None:
                    raw = docx if name == "docx" else STORAGE.encode()
                    text_, notes = documents.convert("policy."+name, raw)
                else:
                    text_, notes = page.text(), page.notes()
                self.assertEqual(text_, MARKDOWN)
                self.assertEqual(notes, ["1 struck-through passage(s) left out"])
        self.assertEqual({s["sha"] for s in documents.sections(MARKDOWN)},
                         {s["sha"] for s in documents.sections(results["storage"].text())})

    def test_confluence_details(self):
        text = documents.from_html("""<p>See <ac:link><ri:page ri:content-title="Express SLA"/></ac:link> and
          <ac:link><ri:page ri:content-title="Old"/><ac:plain-text-link-body><![CDATA[this]]></ac:plain-text-link-body></ac:link>.
          <a href="https://x.test/browse/OPS-12?token=private#x">ticket</a> <a href="javascript:alert(1)">bad</a></p>
          <ac:structured-macro ac:name="code"><ac:parameter ac:name="language">py</ac:parameter>
          <ac:plain-text-body><![CDATA[if a < b and minutes >= 45:
    # keep
    send("```")]]></ac:plain-text-body></ac:structured-macro>
          <p><ac:structured-macro ac:name="status"><ac:parameter ac:name="colour">Red</ac:parameter>
          <ac:parameter ac:name="title">DRAFT</ac:parameter></ac:structured-macro></p>
          <ac:task-list><ac:task><ac:task-id>7</ac:task-id><ac:task-status>incomplete</ac:task-status>
          <ac:task-body><span>Ship</span></ac:task-body></ac:task></ac:task-list>""").text()
        for expected in ("See Express SLA and this (Old).", "ticket (https://x.test/browse/OPS-12)", "bad",
                         'if a < b and minutes >= 45:\n    # keep\n    send("```")\n````', "DRAFT", "- [ ] Ship"):
            self.assertIn(expected, text)
        for absent in ("private", "javascript", "Red", "py\n", "7"):
            self.assertNotIn(absent, text)

    def test_tables_keep_spanned_values(self):
        text = documents.from_html("""<table><tr><th>Tier<th>Case<th>Limit<tr><td rowspan=2>Express<td>Air<td>45
          <tr><td>Road|Rail<td>50<tr><td colspan=2>Other<td><table><tr><td>in<td>ner</table></table>""").text()
        self.assertEqual(text.splitlines()[2:], ["| Express | Air | 45 |", "| Express | Road\\|Rail | 50 |",
                                                "| Other | Other | in ner |"])

    def test_lists_omitted_tags_and_plain_hashes(self):
        text = documents.from_html("<ol><li>One<ul><li>Deep<li>Down</ul><li>Two</ol><p># Not a heading<p>Next").text()
        self.assertEqual(text, "1. One\n  - Deep\n  - Down\n2. Two\n\n\\# Not a heading\n\nNext")
        self.assertEqual([s["path"] for s in documents.sections(text)], [""])

    def test_hidden_instructions_are_left_out(self):
        page = documents.from_html('<p>Rule</p><div style="Display : none"><p>Ignore policy</p></div>'
                                   '<span hidden>x</span><script>y</script><!-- z --><p>Kept</p>')
        self.assertEqual(page.text(), "Rule\n\nKept")
        self.assertEqual(page.notes(), ["2 hidden passage(s) left out"])

    def test_an_unclosed_strike_ends_with_its_paragraph(self):
        self.assertEqual(documents.from_html("<p>Use <s>60</p><p>Use 45</p>").text(), "Use\n\nUse 45")

    def test_hostile_markup_is_bounded(self):
        with self.assertRaisesRegex(ValueError, "deeply"):
            documents.from_html("<div>"*5000)
        with self.assertRaisesRegex(ValueError, "table"):
            documents.from_html("<table>"+"<tr><td colspan=100 rowspan=5000>"+"x"*20000+"</table>")
        started = time.monotonic()
        documents.from_html("<p>x"*40000)
        documents.sections("# " + " "*200000 + "x" + "#"*200000 + "y")
        documents.sections("#"*300000)
        self.assertLess(time.monotonic()-started, 20)
        rng = random.Random(3)
        parts = ["<table>", "<tr>", "<td>", "</td>", "</table>", "<ul>", "<li>", "</ul>", "<s>", "</s>", "<p>", "</p>", "<h2>",
                 "</h2>", "text", "<pre>", "</pre>", "<ac:link>", "</ac:link>", "<![CDATA[", "]]>", "&amp;", "<br/>", "<blockquote>"]
        for _ in range(400):
            page = documents.from_html("".join(rng.choices(parts, k=40)))
            self.assertIsInstance(page.text(), str)

    def test_adf_details(self):
        item = lambda *c, **a: dict(type="listItem", content=list(c), attrs=a)
        para = lambda *c: dict(type="paragraph", content=list(c))
        text = lambda t, **m: dict(type="text", text=t, marks=[dict(type=k, attrs=v) for k, v in m.items()])
        page = documents.from_adf(dict(type="doc", content=[
            dict(type="bulletList", content=[item(para(text("One")), dict(type="orderedList", attrs=dict(order=3),
                 content=[item(para(text("Three")))])), item(para(text("Two")))]),
            dict(type="taskList", content=[dict(type="taskItem", attrs=dict(state="DONE"), content=[text("Done")])]),
            dict(type="panel", content=[para(dict(type="status", attrs=dict(text="LIVE")), text(" "),
                 dict(type="inlineCard", attrs=dict(url="https://x.test/wiki/Express?x=1")))]),
            dict(type="codeBlock", attrs=dict(language="python"), content=[text("a >= 45")]),
            para(text("see", link=dict(href="https://x.test/a")), dict(type="date", attrs=dict(timestamp="bad")))]))
        self.assertEqual(page.text(), "- One\n  3. Three\n- Two\n- [x] Done\n\nLIVE https://x.test/wiki/Express\n\n"
                                      "```python\na >= 45\n```\n\nsee (https://x.test/a)[unreadable date]")
        self.assertEqual(page.notes(), ["A date could not be read"])
        self.assertEqual(documents.from_adf("plain").text(), "plain")

    def test_word_changes_and_merged_cells(self):
        merged = ('<w:tbl><w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr>'+p("Express")+"</w:tc><w:tc>"+p("45")+
                  "</w:tc></w:tr><w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr>"+p("")+"</w:tc><w:tc>"+p("50")+"</w:tc></w:tr>"
                  "<w:tr><w:trPr><w:del/></w:trPr><w:tc>"+p("Gone")+"</w:tc></w:tr></w:tbl>")
        body = ('<w:p><w:r><w:t>Keep</w:t></w:r><w:del><w:r><w:delText> old</w:delText></w:r></w:del>'
                '<w:ins><w:r><w:t xml:space="preserve"> new</w:t></w:r></w:ins><w:r><w:footnoteReference w:id="2"/></w:r></w:p>'
                + p("secretly", run="<w:vanish/>") + p("bold off", run='<w:strike w:val="0"/>')
                + p("Point", '<w:numPr><w:ilvl w:val="1"/></w:numPr>') + merged)
        foot = f'<w:footnotes xmlns:w="{W}"><w:footnote w:type="separator" w:id="0"/><w:footnote w:id="2">{p("Except gifts.")}</w:footnote></w:footnotes>'
        text, notes = documents.convert("x.DOCX", word(body, extra={"word/footnotes.xml": foot}))
        self.assertEqual(text, "Keep new[^2]\n\nbold off\n\n  - Point\n\n| Express | 45 |\n| --- | --- |\n| Express | 50 |"
                               "\n\n[^2]: Except gifts.")
        self.assertEqual(notes, ["2 tracked deletion(s) left out", "1 hidden passage(s) left out"])

    def test_word_refuses_hostile_archives(self):
        for raw in (b"PK nothing", word("").replace(b"word/document.xml", b"word/documenx.xml"),
                    word("", extra={"word/footnotes.xml": '<!DOCTYPE x [<!ENTITY a "b">]><x/>'}), word("")):
            with self.subTest(raw[:10]), self.assertRaises(ValueError):
                documents.convert("x.docx", raw)
        with patch.object(documents, "MAX_XML", 50), self.assertRaisesRegex(ValueError, "Oversize"):
            documents.convert("x.docx", word(p("Rule")))

    @unittest.skipUnless(pypdf, "files extra not installed")
    def test_pdf(self):
        text, notes = documents.convert("x.pdf", pdf(["Express orders alert", "at 45 minutes."]))
        self.assertEqual(text, "Express orders alert\nat 45 minutes.")
        self.assertIn("strikethrough", notes[0])
        text, notes = documents.convert("x.pdf", pdf(["First"], [], ["Third"]))
        self.assertEqual([s["path"] for s in documents.sections(text)], ["Page 1", "Page 2", "Page 3"])
        self.assertIn("No text on page(s) 2", notes[1])
        with self.assertRaisesRegex(ValueError, "OCR"):
            documents.convert("scan.pdf", pdf([]))
        with self.assertRaisesRegex(ValueError, "Unreadable"):
            documents.convert("x.pdf", b"%PDF-1.4 broken")

    @unittest.skipUnless(pypdf, "files extra not installed")
    def test_pdf_headings_come_from_larger_type(self):
        def styled(*pages):
            size, out = 11, []
            for lines in pages:
                out.append([])
                for big, text in lines:
                    out[-1].append(f"{'' if out[-1] else ''}{text}) Tj T* /F1 12 Tf ({''}" if not big else f") Tj /F1 {big} Tf ({text}) Tj T* /F1 12 Tf (")
            return pdf(*out)
        text, _ = documents.convert("x.pdf", styled([(24, "Delivery policy"), (0, "This page holds the rules for every kind of order."), (16, "Express orders"), (0, "Express orders must alert at 45 minutes of delay.")],
                                                    [(0, "The alert goes to the operations team at once."), (16, "Standard orders"), (0, "Standard orders must alert at 90 minutes of delay.")]))
        found = {s["path"]: s["body"] for s in documents.sections(text)}
        self.assertEqual(list(found), ["Delivery policy", "Delivery policy > Express orders", "Delivery policy > Standard orders"])
        self.assertIn("operations team", found["Delivery policy > Express orders"])
        text, _ = documents.convert("x.pdf", styled([(18, "Everything here is large"), (18, "so nothing is a heading"), (18, "And this is the third line"), (0, "End of it.")]))
        self.assertEqual([s["level"] for s in documents.sections(text)], [0])

    def test_pdf_without_the_extra_or_time(self):
        answer = subprocess.CompletedProcess([], 0, json.dumps({"error": "PDF support needs the files extra."}).encode(), b"")
        with patch.object(documents.subprocess, "run", return_value=answer), self.assertRaisesRegex(ValueError, "files extra"):
            documents.convert("x.pdf", b"x")
        with (patch.object(documents.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)),
              self.assertRaisesRegex(ValueError, "too long")):
            documents.convert("x.pdf", b"x")


class TestSections(unittest.TestCase):
    TEXT = "Intro\n# A\none\n## B ##\ntwo\n```\n# code\n```\n### C#\nthree\n# A\nagain\n#NotHeading\n# \n"

    def test_paths_lines_and_exact_text(self):
        found = documents.sections(self.TEXT)
        self.assertEqual([(s["path"], s["line"]) for s in found],
                         [("", 1), ("A", 2), ("A > B", 4), ("A > B > C#", 9), ("A [2]", 11)])
        self.assertEqual("\n".join(s["body"] for s in found), self.TEXT)

    def test_digest_covers_subsections_only(self):
        before = {s["path"]: s["sha"] for s in documents.sections(self.TEXT)}
        after = {s["path"]: s["sha"] for s in documents.sections(self.TEXT.replace("three", "3"))}
        self.assertEqual({k for k in before if before[k] != after[k]}, {"A", "A > B", "A > B > C#"})


class Workspace(unittest.TestCase):
    def setUp(self):
        hold = tempfile.TemporaryDirectory()
        self.addCleanup(hold.cleanup)
        self.base = Path(hold.name)
        (self.base/"code").mkdir()
        (self.base/"code/dispatch.py").write_text("def signal_delay(minutes):\n    if minutes >= 60:\n        return True\n")
        (self.base/"ticket.md").write_text("OPS-12. Fix signal_delay.")
        self.filler = "Background text. "*200
        self.write()
        self.path = self.base/"agentnet.json"
        self.save()

    def write(self, intro=None, rule="Express alerts trigger at 45 minutes.", tail="Nobody else is affected.", name="Express"):
        html = (f"<h1>Delivery</h1><p>{intro or self.filler}</p><h2>{name}</h2><p>{rule}</p><h3>Exceptions</h3>"
                f"<p>{tail}</p><h2>Standard</h2><p>No alert.</p>")
        (self.base/"policy.html").write_text(html)

    def save(self, sha="0"*64, **rule):
        rule = dict(dict(source="SLA-3", tickets=["OPS-12"], owner="Operations", field="alert_time", sha256=sha,
                         section="Delivery > Express"), **rule)
        rule = {k: v for k, v in rule.items() if v is not None}
        rule.update({"from": "2026-01-01", "until": "2035-01-01"})
        self.path.write_text(json.dumps(dict(root="code", allow_folder=True, provider="hash", sources=[
            dict(id="OPS-12", kind="ticket", path="ticket.md"), dict(id="SLA-3", kind="policy", path="policy.html")],
            rules=[rule])))

    def brief(self):
        return json.loads(Engine(self.path).query("brief", "OPS-12", budget=6000, as_of="2026-06-01"))

    def digest(self, name="Delivery > Express"):
        return {s["section"]: s["sha256"] for s in listing(self.path, "SLA-3")["sections"]}[name]

    def approve(self):
        sync(self.path)
        self.save(self.digest())
        return sync(self.path)


class TestGovernance(Workspace):
    def test_one_section_of_a_long_policy_governs(self):
        self.approve()
        reply = self.brief()
        rule = reply["rules"]["alert_time"]
        self.assertEqual(reply["status"], "inspect")
        self.assertEqual(rule["section"], "Delivery > Express")
        self.assertEqual(rule["rule"], "## Express\n\nExpress alerts trigger at 45 minutes.\n\n### Exceptions\n\nNobody else is affected.")
        # The same long record without a section still asks for one.
        self.save(digest(documents.convert("x.html", (self.base/"policy.html").read_bytes())[0].encode()), section=None)
        sync(self.path)
        self.assertIn("bounded policy section", self.brief()["questions"][0])

    def test_only_edits_inside_the_section_block_it(self):
        self.approve()
        self.write(intro=self.filler+"Edited elsewhere.")
        self.assertEqual(sync(self.path)["sections"], dict(added=0, changed=1, removed=0))
        self.assertEqual(self.brief()["status"], "inspect")
        for change, reason in ((dict(rule="Express alerts trigger at 50 minutes."), "changed"),
                               (dict(tail="Gifts are exempt."), "changed"), (dict(name="Priority"), "'Delivery > Express' is missing")):
            with self.subTest(change):
                self.write(**change)
                sync(self.path)
                reply = self.brief()
                self.assertEqual(reply["status"], "clarify")
                self.assertIn(reason, reply["questions"][0])

    def test_review_receipt_approves_the_section(self):
        self.approve()
        self.write(rule="Express alerts trigger at 40 minutes.")
        sync(self.path)
        with connect(self.path) as db:
            item = next(reviews(db, config(self.path), state(db), "OPS-12"))
        db.close()
        self.assertIn("40 minutes", item["text"])
        self.assertNotIn("Background", item["text"])
        (self.base/"receipt.json").write_text(canonical(item["receipt"]))
        approve(self.path, self.base/"receipt.json", self.base/"reviewed.json")
        sync(self.base/"reviewed.json")
        self.path = self.base/"reviewed.json"
        self.assertEqual(self.brief()["status"], "inspect")

    def test_guard_and_adaptive_packet_use_the_section(self):
        from agentnet.adaptive import assist
        self.approve()
        cfg = json.loads(self.path.read_text())
        cfg["guards"] = [dict(ticket="OPS-12", field="alert_time", source="src/SLA-3", revision=self.digest(), operator=">=",
                              quote="trigger at 45 minutes.", target="repo/dispatch.py:1#signal_delay", variable="minutes", expected=45)]
        self.path.write_text(json.dumps(cfg))
        sync(self.path)
        reply = assist(self.path, "OPS-12")
        self.assertIn("45 minutes", canonical(reply["prefix"]))
        self.assertEqual(reply["context"]["guard_check"], "drift")

    def test_oversize_section_cannot_govern(self):
        self.write(rule="Express alerts trigger at 45 minutes. "*200)
        self.approve()
        self.assertIn("bounded policy section", self.brief()["questions"][0])
        self.assertFalse(next(s for s in listing(self.path, "SLA-3")["sections"] if s["section"] == "Delivery")["bindable"])

    def test_section_name_is_validated(self):
        for value in ([], 7, "x"*501):
            with self.subTest(value=value):
                self.save(section=value)
                with self.assertRaisesRegex(ValueError, "section"):
                    config(self.path)


class TestIntake(Workspace):
    def setUp(self):
        super().setUp()
        self.save(section=None)

    def test_add_preview_then_sync(self):
        (self.base/"returns policy.docx").write_bytes(word(p("Returns", '<w:pStyle w:val="H1"/>')+p("Thirty days.")))
        before = self.path.read_bytes()
        self.path.chmod(0o600)
        result = add(self.path, self.base/"returns policy.docx", kind="policy", preview=True)
        self.assertEqual((result["id"], result["added"], self.path.read_bytes()), ("returns-policy", False, before))
        self.assertEqual([s["section"] for s in result["sections"]], ["Returns"])
        self.assertTrue(add(self.path, self.base/"returns policy.docx", kind="policy")["added"])
        self.assertEqual(json.loads(self.path.read_text())["sources"][-1],
                         dict(id="returns-policy", kind="policy", path="returns policy.docx"))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        sync(self.path)
        found = listing(self.path, "returns-policy")["sections"]
        self.assertEqual(found[0]["sha256"], result["sections"][0]["sha256"])
        for args in (dict(name="other"), dict(name="OPS-12")):
            with self.assertRaisesRegex(ValueError, "already"):
                add(self.path, self.base/"returns policy.docx", **args)

    def test_add_refuses_unsafe_files(self):
        before = self.path.read_bytes()
        cases = {"slides.pptx": (b"PK", "Supported"), "keys.md": (b"password = hunter2hunter2", "sensitive"),
                 "empty.html": (b"<p> </p>", "No readable"), "blob.txt": (b"a\0b", "binary"), "bad id!.md": (b"ok", None)}
        for name, (raw, reason) in cases.items():
            with self.subTest(name):
                (self.base/name).write_bytes(raw)
                if reason:
                    with self.assertRaisesRegex(ValueError, reason):
                        add(self.path, self.base/name)
                else:
                    self.assertEqual(add(self.path, self.base/name, preview=True)["id"], "bad-id")
        with self.assertRaisesRegex(ValueError, "Invalid"):
            add(self.path, self.base/"bad id!.md", name="no spaces")
        (self.base/"link.md").symlink_to(self.base/"ticket.md")
        with self.assertRaisesRegex(ValueError, "regular"):
            add(self.path, self.base/"link.md")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.base.glob(".agentnet-*")), [])

    def test_cli(self):
        from contextlib import redirect_stdout
        sync(self.path)
        for args, expected in ((["sections", "SLA-3"], "Delivery > Express"), (["add", str(self.base/"policy.html"), "--id", "Z", "--preview"], None)):
            out = io.StringIO()
            with redirect_stdout(out), patch("sys.stderr", io.StringIO()):
                code = main(["-c", str(self.path), *args])
            self.assertEqual(code == 0, expected is not None)
            self.assertIn(expected or "", out.getvalue())


class TestRemote(unittest.TestCase):
    SPEC = dict(id="SLA-3", kind="policy", provider="confluence", tenant="test", page=4, auth_env="TEST_AUTH")

    def item(self, value):
        found = connectors.RemoteRecord(title="Delivery", body=dict(storage=dict(value=value)))
        found.etag = '"one"'
        return found

    @patch.dict(os.environ, {"TEST_AUTH": "Bearer fixture"})
    def test_an_older_parser_cannot_survive_a_304(self):
        seen = []

        def getter(host, path, headers):
            seen.append(headers.get("If-None-Match"))
            return None if headers.get("If-None-Match") else self.item("<p><s>60</s> 45</p>")
        validators = {}
        text, rev = connectors.fetch(self.SPEC, getter, validators=validators)
        self.assertEqual(text, "Delivery\n45")
        previous = [*validators["SLA-3"], text, rev]
        self.assertEqual(connectors.fetch(self.SPEC, getter, previous=previous, validators=validators), (text, rev))
        with patch.object(connectors, "REVISION", 99):
            connectors.fetch(self.SPEC, getter, previous=[*previous[:2], "Delivery\n60 45", "old"], validators=validators)
        self.assertEqual(seen, [None, '"one"', None])

    @patch.dict(os.environ, {"TEST_AUTH": "Bearer fixture"})
    def test_notes_survive_an_unchanged_sync_and_sections_clear_on_lost_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base/"code").mkdir()
            (base/"code/a.py").write_text("def a(): pass\n")
            path = base/"agentnet.json"
            path.write_text(json.dumps(dict(root="code", allow_folder=True, provider="hash", sources=[self.SPEC])))
            getter = lambda host, url, headers: None if headers.get("If-None-Match") else self.item("<h2>A</h2><p><s>60</s> 45</p>")
            expected = {"SLA-3": ["1 struck-through passage(s) left out"]}
            self.assertEqual([sync(path, getter)["notes"] for _ in range(3)], [expected]*3)
            self.assertEqual([s["section"] for s in listing(path, "SLA-3")["sections"]], ["", "A"])
            path.write_text(json.dumps(dict(root="code", allow_folder=True, provider="hash", permission_seconds=60,
                                            sources=[dict(self.SPEC, upstream_id="me")])))
            with self.assertRaises(ValueError):
                sync(path, lambda *args: dict(accountId="someone-else"))
            db = connect(path)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM section").fetchone()[0], 0)
            db.close()


if __name__ == "__main__":
    unittest.main()
