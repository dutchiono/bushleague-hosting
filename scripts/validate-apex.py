#!/usr/bin/env python3
"""Offline checks for the Bushleague apex and its manual publish guard."""
import argparse
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

class Page(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.ids, self.refs = set(), []
        self.title = self.card = self.in_anchor = False
        self.cards = 0
        self.feed(html)
        self.close()
        if self.in_anchor or not self.title or not self.cards:
            raise ValueError("missing title/cards or unclosed anchor")

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "title":
            self.title = True
        if "id" in fields:
            value = fields["id"]
            if not value or value in self.ids:
                raise ValueError(f"invalid or duplicate id: {value}")
            self.ids.add(value)
        for key in ("href", "src"):
            if fields.get(key):
                self.refs.append(fields[key])
        if tag == "a":
            if self.in_anchor:
                raise ValueError("nested anchor")
            self.in_anchor = True
            self.card = "card" in fields.get("class", "").split()
            if self.card and not fields.get("href"):
                raise ValueError("card has no link")

    def handle_endtag(self, tag):
        if tag == "a":
            if not self.in_anchor:
                raise ValueError("unexpected closing anchor")
            self.in_anchor = False
            self.cards += self.card

def validate_html(html):
    page = Page(html)
    for ref in page.refs:
        parsed = urlsplit(ref)
        if parsed.scheme == "https" and parsed.hostname:
            continue  # Do not contact linked sites.
        if ref.startswith("#") and unquote(parsed.fragment) in page.ids:
            continue
        raise ValueError(f"broken fragment or unsupported link: {ref}")
    return page.cards, len(page.refs)

def validate_guard(text):
    section = re.search(r"(?ms)^on:\s*\n(.*?)(?=^[A-Za-z])", text)
    if not section or re.findall(r"(?m)^  ([a-z_]+):", section[1]) != ["workflow_dispatch"]:
        raise ValueError("publish workflow must be manual only")
    if not re.search(r"(?m)^    inputs:\n      publish:\n        description: [^\n]+\n        type: boolean\n        default: false\s*$", section[1]):
        raise ValueError("publish confirmation must default to false")
    guard = (
        "    needs: validate\n"
        "    if: github.event_name == 'workflow_dispatch' && "
        "github.ref == 'refs/heads/main' && inputs.publish == true"
    )
    if "  deploy:\n" + guard not in text:
        raise ValueError("publish needs validation, main, and explicit confirmation")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("public", type=Path)
    parser.add_argument("deploy_workflow", type=Path)
    args = parser.parse_args()
    index = args.public / "index.html"
    if (args.public.is_symlink() or index.is_symlink() or not index.is_file()
            or set(p.name for p in args.public.iterdir()) != {"index.html"}):
        raise ValueError("legacy apex publisher handles one real public/index.html")
    html, workflow = index.read_text("utf-8"), args.deploy_workflow.read_text("utf-8")
    cards, links = validate_html(html)
    validate_guard(workflow)
    for check, invalid, expected in (
        (validate_html, '<title>Fixture</title><a class="card" href="#missing">Fixture</a>',
         "broken fragment"),
        (validate_guard, workflow.replace("  workflow_dispatch:", "  push:", 1), "manual only"),
        (validate_guard, workflow.replace("default: false", "default: true", 1), "default to false"),
    ):
        try:
            check(invalid)
        except ValueError as exc:
            assert expected in str(exc), exc
        else:
            raise AssertionError("unsafe synthetic case was accepted")
    print(f"PASS: {cards} cards and {links} links checked offline; manual publish guard fails closed.")

if __name__ == "__main__":
    main()
