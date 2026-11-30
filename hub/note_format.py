"""Turn a Note written in simple Markdown into the document Substack's Notes editor stores (bodyJson).

Layout rules (one paragraph per line, Substack adds the spacing):
  **bold**          -> bold text (the hook, labels like "The prompt:")
  > line            -> quote block (consecutive "> " lines share one block)
  ``` ... ```       -> code block (long, multi-line prompts)
  - line            -> bullet list (consecutive "- " lines share one list)
  https://...       -> a clickable link
  blank lines       -> ignored
"""
import re


def parse(path):
    m = re.match(r"---\n(.*?)\n---\n(.*)", path.read_text(), re.S)
    if not m:
        return None
    head = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            head[k.strip()] = v.split(" #")[0].strip().strip('"')
    head.setdefault("when", head.get("when_et", ""))  # older files used when_et
    return head, m.group(2)

TOKEN = re.compile(r"\*\*(.+?)\*\*|(https?://[^\s)]+)")


def inline(text):
    """Text nodes for one line: plain, **bold** and bare links."""
    out, pos = [], 0
    for m in TOKEN.finditer(text):
        if m.start() > pos:
            out.append({"type": "text", "text": text[pos:m.start()]})
        if m.group(1) is not None:
            out.append({"type": "text", "marks": [{"type": "bold"}], "text": m.group(1)})
        else:
            url = m.group(2)
            out.append({"type": "text", "text": url,
                        "marks": [{"type": "link", "attrs": {"href": url, "target": "_blank", "rel": "nofollow ugc noopener", "class": "note-link", "title": None}}]})
        pos = m.end()
    if pos < len(text):
        out.append({"type": "text", "text": text[pos:]})
    return out


def para(text):
    content = inline(text)
    return {"type": "paragraph", "content": content} if content else {"type": "paragraph"}


def to_body_json(md):
    blocks, lines, i = [], md.strip("\n").split("\n"), 0
    while i < len(lines):
        line = lines[i].rstrip()
        if line.startswith("```"):
            code, i = [], i + 1
            while i < len(lines) and not lines[i].startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1  # skip the closing fence
            text = "\n".join(code).strip("\n")
            blocks.append({"type": "codeBlock", "attrs": {"language": None},
                           "content": [{"type": "text", "text": text}] if text else []})
            continue
        if line.startswith(">"):
            quote = []
            while i < len(lines) and lines[i].startswith(">"):
                t = lines[i][1:].strip()
                if t:
                    quote.append(para(t))
                i += 1
            if quote:
                blocks.append({"type": "blockquote", "content": quote})
            continue
        if line.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append({"type": "listItem", "content": [para(lines[i][2:].strip())]})
                i += 1
            blocks.append({"type": "bulletList", "content": items})
            continue
        if line.strip():
            blocks.append(para(line.strip()))
        i += 1
    return {"type": "doc", "attrs": {"schemaVersion": "v1", "title": None}, "content": blocks}


if __name__ == "__main__":
    import json, sys
    print(json.dumps(to_body_json(sys.stdin.read()), indent=1, ensure_ascii=False))
