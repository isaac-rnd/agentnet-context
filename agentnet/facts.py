"""Propose rules, reasons, owners and dates from business pages. Every proposal keeps an exact quote.

Patterns only. No model reads the text and nothing here can govern a change.
"""
import re

from .features import digest

# Raise this when results can change, so stored proposals are read again.
REVISION = 1

NUMBER = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
NUMBER.update(fifteen=15, twenty=20, thirty=30, forty=40, fifty=50, sixty=60, ninety=90)
UNIT = (r"(?:business |working |calendar |consecutive )?(?:second|minute|hour|day|week|month|quarter|year)s?|%|percent|"
        r"(?:characters?|bits?|bytes?|[kmg]b|items?|times?|attempts?|people|persons?|users?|approvals?|approvers?|tickets?|points?|miles?|km)")
VALUE = re.compile(r"(?<![\w.#/-])(?:(?P<cur>[$€£]|USD |EUR |GBP )\s?)?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|"
                   + "|".join(NUMBER) + r")(?P<mag>[kKmM]\b)?(?:\s?\((?:\d+)\))?(?:[\s-]?(?P<unit>" + UNIT + r")(?![\w]))?", re.I)
BEFORE = [(">=", r"at least|(?:a )?minimum(?: of)?|no less than|no fewer than|not less than|no earlier than"),
          ("<=", r"at most|up to|(?:a )?maximum(?: of)?|no more than|not more than|no later than|(?:not|never) (?:exceed|surpass|be (?:more|greater|longer|older|higher) than)|within|limit(?:ed)?(?: to| of)?|capped at|by"),
          (">", r"more than|over|exceed(?:s|ing)?|surpass|greater than|above|longer than|older than|>"),
          ("<", r"less than|under|below|fewer than|shorter than|<"),
          ("at", r"at|after|every|for|of|is|are|to|=")]
AFTER = [(">=", r"or (?:more|greater|longer|older|higher|over|above)|minimum|and (?:above|over)"),
         ("<=", r"or (?:less|fewer|lower|under)|maximum|and (?:below|under)")]
FORBID = re.compile(r"\b(?:must not|must never|mustn't|shall not|shall never|(?<!may or )may not(?! (?:be (?:able|available|possible|aware|necessary|needed|needed|sure)|become|have|know|need|want|always|seem|require|realize|be (?:recogni[sz]ed|displayed|visible|accurate|reflected|applicable|immediately)))|can ?not be|can't be|never|(?:is|are|will) not (?:be )?(?:allowed|permitted|eligible|"
                    r"reimbursable|acceptable|authorized|authorised|covered|accepted)|(?:is|are) (?:strictly )?(?:prohibited|forbidden|ineligible|excluded|disallowed|banned)|"
                    r"prohibited from|agrees? not to|not (?:allowed|permitted|eligible) to|under no circumstances|without (?:the |our |your )?(?:express |explicit )?(?:prior )?(?:written )?(?:consent|approval|permission|authori[sz]ation)|no exceptions?)\b|^(?:please )?(?:do not|don't|never)\b", re.I)
REQUIRE = re.compile(r"\b(?:must|shall|mandatory|(?:is|are|will be|be) (?:\w+ )?(?:required|obligated|obliged)(?! (?:information|fields?)\b)|requires? (?:that|approval|prior|written|a |an |at )|"
                     r"(?:has|have) to be|(?:is|are) (?:to be|subject to)|(?:is|are|be) (?:\w+ )?responsible for|agrees? to comply|(?:has|have) (?:a|the) responsibility to|will be subject to|(?:is|are) necessary (?:before|for|prior)|will (?:at all times|immediately|promptly|indemnify)|needs? (?:prior |written )?approval)\b", re.I)
ALLOW = re.compile(r"\b(?:may only|can only|(?:is|are|will be) only (?:\w+ed|given|available|valid)|provided (?:that )?the|for no other purpose|only (?:be |apply|applies|for|if|when|after|with)|(?<!the )only [\w-]+(?: [\w-]+){0,4} (?:may|can|are|is|get|gets|receive|qualify)|"
                   r"(?:is|are) (?:only )?(?:eligible|entitled|allowed|permitted|exempt|not required)|qualif(?:y|ies) for|(?<!not )(?<!almost )(?<!nearly )always(?! (?:welcome|feel|remember|possible|easy)))\b", re.I)
ADVISE = re.compile(r"\b(?:should|recommended|encouraged|ideally|preferably|try to|strive|consider|aim to|expected to)\b", re.I)
LIMITING = re.compile(r"\b(?:at least|at most|up to|no more than|not more than|no less|no fewer|no later|within|maximum|minimum|limit(?:ed)?|cap(?:ped)?|exceed\w*|threshold|deadline|"
                      r"more than|less than|greater than|over|under|above|below|surpass|every|triggers?|expires?|retain\w*|valid for|sla|due|must|shall|required?|get|gets|receives?)\b", re.I)
# Questions, history, examples, hopes and how-to steps are not rules, whatever words they use.
NOISE = re.compile(r"(?i)(\?\s*$|^(?:for example|e\.g\.|example|note that the previous|fun fact|if you (?:have|need|are unsure|want)\b.*\b(?:ask|contact|reach out|see|refer|check)\b)|"
                   r"\b(?:we (?:believe|hope|strive|aim|try|love|value|recognize|understand)|our (?:mission|goal|vision)|it is important to (?:note|remember)|must have been|"
                   r"(?:no further action|represents and warrants|understands and agrees|taken to mean|shall (?:create|terminate|govern|be the governing)|scroll to|click)\b|you (?:may|might|can|will) (?:need|want|see|find|notice|have) |feel free|may sometimes|can always|always available|never be ambiguity|(?:don't|do not) (?:panic|hesitate|worry|forget)|can make it|is designed to|helps? (?:you|us|to)|as required|if (?:needed|required|necessary)|(?:when|where) required)\b)")
PAST = re.compile(r"\b(?:was|were|had|grew|increased|decreased|launched|announced|completed|previously|used to|historically|in (?:FY|Q[1-4])\s?\d)\b", re.I)
STEP = re.compile(r"^(?:\*\*|__)?(?:click|select|open|go to|navigate|enter|choose|copy|paste|log ?in|sign in|download|upload|scroll|type|press|search|add|create|make (?:a|sure)|"
                  r"review|check|verify|ensure|use|send|set|update|assign|post|ask|see|view|fill|submit|save|run|start|find|look|read|visit|complete|attach|include|confirm|apply)\b", re.I)
INSTRUCT = re.compile(r"^(?:if|when|once|after)\b[^,]{3,160},\s*(?:then )?(?:please |you can )?(?:send|mark|apply|click|select|proceed|use|open|add|see|ask|contact|post|tag|create|navigate|go)\b", re.I)
REASON = re.compile(r"\b(?:because|so that|in order to|due to|the reason|rationale|why\b.{0,40}:|(?:this|which|that) (?:ensures|prevents|allows|protects|gives|avoids)|"
                    r"to (?:ensure|avoid|prevent|protect|comply|reduce|maintain|satisfy|limit)|needs?\b.{3,60}\bbefore)\b", re.I)
PURPOSE = re.compile(r"\bneeds?\b.{3,80}\b(?:before|to (?:act|react|respond|prepare|plan|review))\b", re.I)
OWNER = re.compile(r"(?:^|\b)(?i:(?:policy |process |document |page |rule |business )?owner(?:ship)?|dri|directly responsible individual|approver|maintainer|point of contact|contact)"
                   r"(?:\*\*|__)?\s*(?::|\b(?i:is)\b|=)\s*(?:\*\*|__)?\s*(?P<who>(?:the )?@?[A-Z][\w&@.'’/-]*(?: (?:of |and |& |the )?[A-Z&][\w&.'’/-]*){0,5})|"
                   r"(?i:owned|maintained|approved) by (?P<by>(?:the )?[A-Z][\w&.'’/-]*(?: (?:of |and |& )?[A-Z&][\w&.'’/-]*){0,5})")
MONTH = "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
DATE = re.compile(r"\b(effective|valid|in (?:effect|force)|applies|expires?|until|starting|as of|from)\b[^.\n|]{0,24}?\b(\d{4}-\d{2}-\d{2}|(?:"+MONTH+r")\.? \d{1,2},? \d{4}|\d{1,2} (?:"+MONTH+r") \d{4})", re.I)
REPLACES = re.compile(r"\b(?:replaces|supersedes|superseded by|replaced by|(?:is|are|has been|now) (?:deprecated|obsolete|retired)|no longer (?:applies|apply|valid|in effect|in force|used))\b", re.I)
ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|approx|no|inc|ltd|dr|mr|ms|mrs|st|fig|sec|u\.s|a\.m|p\.m)|\b[A-Z])\.$", re.I)
BULLET = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+(?:\[[ xX]\]\s+)?")


def sentences(text, start=0):
    """Yield offsets of sentences inside one paragraph or cell."""
    begin = 0
    for m in re.finditer(r"[.!?][\"”)*_]*(?=\s+[\"“(*_\[]*[A-Z0-9])", text):
        if ABBREVIATION.search(text[max(begin, m.start()-12):m.start()+1]):
            continue
        yield start+begin, start+m.end()
        begin = m.end()
    yield start+begin, start+len(text)


def units(text):
    """Yield (offset, quote, lead, header) for each reviewable statement. Code and headings are skipped."""
    lines, at = [], 0
    for line in text.split("\n"):
        lines.append((at, line))
        at += len(line)+1
    fence, lead, header, paragraph, hidden, block = None, None, None, None, False, None

    def split(begin, end):
        for a, b in sentences(text[begin:end], begin):
            quote = text[a:b]
            a += len(quote)-len(quote.lstrip())
            quote = quote.strip()
            if len(quote) > 2:
                yield a, quote

    for n, (offset, line) in enumerate(lines + [(at, "")]):
        bare = line.strip()
        tick = re.match(r"(`{3,}|~{3,})", bare)
        if fence:
            fence = None if tick and tick[1][0] == fence[0] and len(tick[1]) >= len(fence) else fence
            continue
        special = tick or not bare or re.match(r"#{1,6}\s", bare) or bare.startswith(("|", "{{", "<!--", "<")) or BULLET.match(line) or re.fullmatch(r"[-=*_ ]{3,}", bare)
        if paragraph is not None and special:
            for a, quote in split(*paragraph):
                yield a, quote, None, None
                # A paragraph ending in a colon introduces the list or table below it.
                lead = quote if quote.endswith(":") else None
                block = None
            paragraph = None
        if tick:
            fence = tick[1]
            continue
        if "<!--" in bare:
            hidden = "-->" not in bare
            continue
        if hidden:
            hidden = "-->" not in bare
            continue
        if not bare:
            header = None
            continue
        if re.match(r"#{1,6}\s", bare):
            lead = header = None
        elif bare.startswith("|"):
            if re.fullmatch(r"[|:\- ]+", bare):
                continue
            if header is None:
                # An introduction belongs to the block right below it, not to later ones.
                lead, block, header = None if block else lead, "table", bare
                continue
            yield offset+line.index("|"), bare, lead, header
        elif BULLET.match(line):
            lead, block = None if block == "table" else lead, "list"
            begin = offset+BULLET.match(line).end()
            parts = list(split(begin, offset+len(line)))
            for a, quote in parts:
                yield a, quote, lead, None
            if parts and parts[-1][1].endswith(":"):
                lead = parts[-1][1]
        elif special:
            continue
        elif paragraph is None:
            skip = len(line)-len(line.lstrip("> "))
            paragraph = (offset+skip, offset+len(line))
        else:
            paragraph = (paragraph[0], offset+len(line))


CONDITION = re.compile(r"\b(?:if|when|where|whether|unless|once|as)\b[^,;.]{0,70}?\b(?:required|mandatory|responsible for)\b|\bnot required\b|(?:does|do|did) not require\b", re.I)


def plain(quote):
    """Read past Markdown links and emphasis without changing the quote."""
    quote = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", quote)
    return re.sub(r"\((?:https?://|/)[^)]*\)|https?://\S+|[*_`]{1,3}(?=\S)|(?<=\S)[*_`]{1,3}", "", quote)


STRICT = re.compile(r"\b(?:at least|at most|up to|no more than|not more than|no less than|no fewer than|no later than|maximum|minimum)\b", re.I)


def values(text, header=None):
    """Numbers with a unit or currency, and how the sentence compares against them."""
    found = []
    if header:
        # A column heading can carry the unit for a bare number in its cells.
        for name, cell in zip(header.strip("| ").split("|"), text.strip("| ").split("|")):
            unit = re.search(r"\b(second|minute|hour|day|week|month|year|percent)s?\b|%", name, re.I)
            number = re.fullmatch(r"\s*(\d{1,9})\s*", cell)
            if unit and number:
                found.append(dict(number=int(number[1]), unit="percent" if unit[0] == "%" else unit[1].lower(), op="at"))
        if found:
            return found[:8]
    for m in VALUE.finditer(text):
        unit, money = (m["unit"] or "").strip().lower(), (m["cur"] or "").strip()
        if not unit and not money:
            continue
        raw = m["num"].lower().replace(",", "")
        number = NUMBER[raw] if raw in NUMBER else float(raw) if "." in raw else int(raw)
        number *= {"k": 1000, "m": 1000000}.get((m["mag"] or "").lower(), 1)
        before, after = text[max(0, m.start()-32):m.start()].lower(), text[m.end():m.end()+20].lower()
        op = next((o for o, p in AFTER if re.match(r"[\s,]*(?:"+p+r")\b", after)), None)
        op = op or next((o for o, p in BEFORE if re.search(r"(?:^|(?<![\w]))(?:"+p+r")(?: the| a| an| any)?\s*$", before)), "")
        unit = re.sub(r"^(business|working|calendar|consecutive) ", "", unit)
        unit = "percent" if unit == "%" else unit if unit in ("percent", "people") else unit.removesuffix("s")
        found.append(dict(number=number, unit=money or unit, op=op))
    return found[:8]


def strength(quote, lead=None, header=None):
    """required, forbidden, allowed or limit for a rule. None when a sentence only informs or advises."""
    text = plain(quote).strip()
    # A line that only introduces a list is carried by its items.
    if len(text) < (3 if lead else 12) or len(text) > 900 or text.rstrip("*_ ").endswith(":") or NOISE.search(text) or INSTRUCT.search(text):
        return None
    numbers = values(text)
    past = PAST.search(text)
    if header:
        cells = [c.strip() for c in text.strip("| ").split("|")]
        if REQUIRE.search(text) or FORBID.search(text):
            return "forbidden" if FORBID.search(text) else "required"
        heading = plain(header)
        return "limit" if (numbers or any(re.fullmatch(r"[$€£]?[\d,.]+ ?%?", c) for c in cells[1:])) and re.search(
            r"(?i)\b(limit|max\w*|min\w*|threshold|sla|amount|days?|hours?|minutes?|approv\w*|period|allowance|deadline|retention|within|rate)\b", heading) else None
    if FORBID.search(text) and not past:
        return "forbidden"
    if REQUIRE.search(CONDITION.sub(" ", text)) and not past:
        return "required"
    if ALLOW.search(text) and not past and not ADVISE.search(text):
        return "allowed"
    if numbers and not past and not PURPOSE.search(text) and LIMITING.search(text) and (STRICT.search(text) or not STEP.match(text)):
        return "limit"
    short = re.fullmatch(r"(do not|don'ts?|do)\W*", plain(lead).strip(), re.I) if lead else None
    if short:
        return "required" if short[1].lower() == "do" else "forbidden"
    if lead and not STEP.match(text):
        intro = plain(lead)
        if FORBID.search(intro):
            return "forbidden"
        if REQUIRE.search(intro):
            return "required"
        if re.search(r"(?i)\b(?:eligible|eligibility|entitled|exempt|conditions?|criteria|requirements?|exceptions?|exclusions?)\b", intro) and not ADVISE.search(intro):
            return "allowed"
    return None


def find(text):
    """Facts in one section, in reading order. Each quote is an exact slice of the text."""
    out = []
    for offset, quote, lead, header in units(text):
        # Nobody can review a sentence this long, and it keeps pattern matching cheap.
        if len(quote) > 2000 or len(lead or "") > 2000 or len(header or "") > 2000:
            continue
        line = text.count("\n", 0, offset)+1
        base = dict(line=line, offset=offset, quote=quote)
        seen = plain(quote)
        kind = strength(quote, lead, header)
        if kind:
            fact = dict(base, kind="rule", strength=kind, values=values(seen, plain(header) if header else None))
            if lead and lead != quote:
                fact["lead"] = lead
            if header:
                fact["header"] = header
            out.append(fact)
        if REASON.search(seen) and not NOISE.search(seen) and len(seen) < 600:
            out.append(dict(base, kind="reason"))
        who = OWNER.search(seen)
        if who:
            name = re.sub(r"[.,;:]+$", "", (who["who"] or who["by"]).strip())
            if len(name) > 2 and name.lower() not in ("the", "this", "you", "your"):
                out.append(dict(base, kind="owner", value=name))
        elif header:
            heads, cells = ([c.strip(" *") for c in plain(x).strip("| ").split("|")] for x in (header, quote))
            for h, c in zip(heads, cells):
                if re.fullmatch(r"(?i)(?:policy |process )?(?:owner|dri|approver)s?", h) and 2 < len(c) < 80:
                    out.append(dict(base, kind="owner", value=c))
        when = DATE.search(seen)
        if when:
            out.append(dict(base, kind="date", value=when[2], word=when[1].lower()))
        if REPLACES.search(seen) and len(seen) < 400:
            newer = re.search(r"(?i)\b(?:replaces|supersedes)\b", seen) and not re.search(r"(?i)superseded by|replaced by|deprecated|obsolete|retired", seen)
            out.append(dict(base, kind="replaces", value="newer" if newer else "outdated"))
    for fact in out:
        fact["id"] = digest([fact["kind"], fact.get("lead"), " ".join(fact["quote"].split())])[:16]
    return out
