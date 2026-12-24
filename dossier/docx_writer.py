"""A small Word (.docx) writer using only the standard library (zipfile + XML), so it runs where compiled packages are blocked.

Supports: title, headings 1-3, paragraphs with **bold**, bullet and numbered lists, tables (header shading, column
alignment, widths), a shaded callout box, page breaks, header text and 'Page X sur Y' footer. A4, 2 cm margins, Calibri."""
import re
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from xml.sax.saxutils import escape

PAGE_W, PAGE_H, MARGIN = 11906, 16838, 1134
TEXT_W = PAGE_W - 2 * MARGIN
NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
ACCENT = "1F3864"


def _t(text):
    return f'<w:t xml:space="preserve">{escape(text)}</w:t>'


def _runs(text, bold=False, italic=False, size=None, color=None):
    """'a **b** c' -> runs, with **...** toggling bold."""
    out = []
    for i, part in enumerate(re.split(r"\*\*", text)):
        if part == "":
            continue
        b = bold or (i % 2 == 1)
        rpr = ("<w:b/>" if b else "") + ("<w:i/>" if italic else "") + (f'<w:color w:val="{color}"/>' if color else "") + \
              (f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>' if size else "")
        lines = part.split("\n")
        for j, line in enumerate(lines):
            if j:
                out.append(f"<w:r>{'<w:rPr>' + rpr + '</w:rPr>' if rpr else ''}<w:br/></w:r>")
            out.append(f"<w:r>{'<w:rPr>' + rpr + '</w:rPr>' if rpr else ''}{_t(line)}</w:r>")
    return "".join(out)


class Docx:
    def __init__(self, title, author="FundPilot", header_text=None):
        self.title_text, self.author, self.header_text = title, author, header_text or title
        self.body = []

    # ------------------------------------------------------------------ blocks
    def title(self, text, subtitle=None):
        self.body.append(f'<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr>{_runs(text)}</w:p>')
        if subtitle:
            self.body.append(f'<w:p><w:pPr><w:pStyle w:val="Subtitle"/></w:pPr>{_runs(subtitle)}</w:p>')

    def h(self, text, level=1):
        self.body.append(f'<w:p><w:pPr><w:pStyle w:val="Heading{level}"/></w:pPr>{_runs(text)}</w:p>')

    def p(self, text, bold=False, italic=False, align=None, size=None, color=None, after=120, keep_next=False):
        ppr = (f'<w:keepNext/>' if keep_next else "") + f'<w:spacing w:after="{after}"/>' + (f'<w:jc w:val="{align}"/>' if align else "")
        self.body.append(f"<w:p><w:pPr>{ppr}</w:pPr>{_runs(text, bold, italic, size, color)}</w:p>")

    def bullets(self, items):
        for it in items:
            self.body.append(f'<w:p><w:pPr><w:pStyle w:val="ListParagraph"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>{_runs(it)}</w:p>')

    def numbered(self, items, num_id=2):
        for it in items:
            self.body.append(f'<w:p><w:pPr><w:pStyle w:val="ListParagraph"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="{num_id}"/></w:numPr></w:pPr>{_runs(it)}</w:p>')

    def spacer(self, after=120):
        self.body.append(f'<w:p><w:pPr><w:spacing w:after="{after}"/></w:pPr></w:p>')

    def page_break(self):
        self.body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')

    def table(self, rows, header=True, widths=None, align=None, bold_last=False, size=18, shade="D9E2F3", total_rows=()):
        """rows: list of lists of strings. widths: fractions summing to 1. align: per column 'left'|'right'|'center'."""
        n = max(len(r) for r in rows)
        widths = widths or [1 / n] * n
        tw = [int(TEXT_W * w) for w in widths]
        align = align or ["left"] * n
        x = [f'<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="{TEXT_W}" w:type="dxa"/><w:tblLayout w:type="fixed"/>'
             '<w:tblCellMar><w:top w:w="40" w:type="dxa"/><w:left w:w="80" w:type="dxa"/><w:bottom w:w="40" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr>',
             "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in tw) + "</w:tblGrid>"]
        for ri, row in enumerate(rows):
            is_head = header and ri == 0
            is_total = (bold_last and ri == len(rows) - 1) or ri in total_rows
            x.append("<w:tr>" + ('<w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>' if is_head else "<w:trPr><w:cantSplit/></w:trPr>"))
            for ci in range(n):
                cell = row[ci] if ci < len(row) else ""
                shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{shade}"/>' if is_head else ('<w:shd w:val="clear" w:color="auto" w:fill="F2F2F2"/>' if is_total else "")
                jc = "left" if (ci == 0 and not is_head) else align[ci]
                if is_head:
                    jc = "center" if ci else "left"
                x.append(f'<w:tc><w:tcPr><w:tcW w:w="{tw[ci]}" w:type="dxa"/>{shd}</w:tcPr><w:p><w:pPr><w:spacing w:after="0"/><w:jc w:val="{jc}"/></w:pPr>'
                         f'{_runs(str(cell), bold=is_head or is_total, size=size)}</w:p></w:tc>')
            x.append("</w:tr>")
        x.append("</w:tbl>")
        self.body.append("".join(x))
        self.spacer(60)

    def kv_table(self, pairs, widths=(0.32, 0.68), size=20):
        rows = [[f"**{k}**", v] for k, v in pairs]
        self.table(rows, header=False, widths=list(widths), size=size)

    def callout(self, text, fill="FFF4CE", title=None):
        inner = (f'<w:p><w:pPr><w:spacing w:after="40"/></w:pPr>{_runs(title, bold=True)}</w:p>' if title else "") + \
                "".join(f'<w:p><w:pPr><w:spacing w:after="40"/></w:pPr>{_runs(line)}</w:p>' for line in text.split("\n"))
        self.body.append(f'<w:tbl><w:tblPr><w:tblW w:w="{TEXT_W}" w:type="dxa"/><w:tblLayout w:type="fixed"/>'
                         f'<w:tblBorders><w:left w:val="single" w:sz="24" w:space="0" w:color="BF9000"/></w:tblBorders>'
                         f'<w:tblCellMar><w:top w:w="80" w:type="dxa"/><w:left w:w="140" w:type="dxa"/><w:bottom w:w="80" w:type="dxa"/><w:right w:w="140" w:type="dxa"/></w:tblCellMar></w:tblPr>'
                         f'<w:tblGrid><w:gridCol w:w="{TEXT_W}"/></w:tblGrid><w:tr><w:tc><w:tcPr><w:tcW w:w="{TEXT_W}" w:type="dxa"/>'
                         f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/></w:tcPr>{inner}</w:tc></w:tr></w:tbl>')
        self.spacer(80)

    # ------------------------------------------------------------------ package
    def to_bytes(self):
        sect = (f'<w:sectPr><w:headerReference w:type="default" r:id="rId4"/><w:footerReference w:type="default" r:id="rId5"/>'
                f'<w:pgSz w:w="{PAGE_W}" w:h="{PAGE_H}"/><w:pgMar w:top="{MARGIN}" w:right="{MARGIN}" w:bottom="{MARGIN}" w:left="{MARGIN}" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr>')
        document = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{"".join(self.body)}{sect}</w:body></w:document>'
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        files = {
            "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
                '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
                '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
                '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
                '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/></Types>',
            "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/></Relationships>',
            "word/_rels/document.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>'
                '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>'
                '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'
                '<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/></Relationships>',
            "word/document.xml": document,
            "word/styles.xml": _STYLES,
            "word/numbering.xml": _NUMBERING,
            "word/settings.xml": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings {NS}><w:defaultTabStop w:val="708"/><w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>',
            "word/header1.xml": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr {NS}><w:p><w:pPr><w:pStyle w:val="Header"/><w:jc w:val="right"/></w:pPr>{_runs(self.header_text, size=16, color="7F7F7F")}</w:p></w:hdr>',
            "word/footer1.xml": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr {NS}><w:p><w:pPr><w:pStyle w:val="Footer"/><w:jc w:val="center"/></w:pPr>'
                '<w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:t xml:space="preserve">Page </w:t></w:r>'
                '<w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r><w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:t>1</w:t></w:r><w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:fldChar w:fldCharType="end"/></w:r>'
                '<w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:t xml:space="preserve"> sur </w:t></w:r>'
                '<w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:instrText xml:space="preserve"> NUMPAGES </w:instrText></w:r><w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:t>1</w:t></w:r><w:r><w:rPr><w:sz w:val="16"/><w:color w:val="7F7F7F"/></w:rPr><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>',
            "docProps/core.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f'<dc:title>{escape(self.title_text)}</dc:title><dc:creator>{escape(self.author)}</dc:creator><dc:language>fr-FR</dc:language>'
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created><dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>',
            "docProps/app.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Application>FundPilot</Application></Properties>',
        }
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in files.items():
                z.writestr(name, data.encode("utf-8"))
        return buf.getvalue()

    def save(self, path):
        with open(path, "wb") as f:
            f.write(self.to_bytes())


def _style(sid, name, based="Normal", ppr="", rpr="", nxt=None, q=True):
    return (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/>' + (f'<w:basedOn w:val="{based}"/>' if based else "") +
            (f'<w:next w:val="{nxt}"/>' if nxt else "") + ('<w:qFormat/>' if q else "") +
            (f"<w:pPr>{ppr}</w:pPr>" if ppr else "") + (f"<w:rPr>{rpr}</w:rPr>" if rpr else "") + "</w:style>")


_STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {NS}>'
           '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Calibri" w:cs="Calibri"/><w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="fr-FR" w:eastAsia="fr-FR"/></w:rPr></w:rPrDefault>'
           '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
           '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
           + _style("Title", "Title", ppr='<w:spacing w:before="0" w:after="60"/>', rpr=f'<w:b/><w:color w:val="{ACCENT}"/><w:sz w:val="44"/><w:szCs w:val="44"/>', nxt="Normal")
           + _style("Subtitle", "Subtitle", ppr=f'<w:pBdr><w:bottom w:val="single" w:sz="8" w:space="6" w:color="{ACCENT}"/></w:pBdr><w:spacing w:after="240"/>', rpr='<w:color w:val="595959"/><w:sz w:val="24"/><w:szCs w:val="24"/>', nxt="Normal")
           + _style("Heading1", "heading 1", ppr='<w:keepNext/><w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/>', rpr=f'<w:b/><w:color w:val="{ACCENT}"/><w:sz w:val="30"/><w:szCs w:val="30"/>', nxt="Normal")
           + _style("Heading2", "heading 2", ppr='<w:keepNext/><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/>', rpr=f'<w:b/><w:color w:val="2F5496"/><w:sz w:val="25"/><w:szCs w:val="25"/>', nxt="Normal")
           + _style("Heading3", "heading 3", ppr='<w:keepNext/><w:spacing w:before="160" w:after="60"/><w:outlineLvl w:val="2"/>', rpr='<w:b/><w:color w:val="404040"/><w:sz w:val="22"/><w:szCs w:val="22"/>', nxt="Normal")
           + _style("ListParagraph", "List Paragraph", ppr='<w:spacing w:after="60"/><w:ind w:left="720"/>')
           + _style("Header", "header", q=False, ppr='<w:spacing w:after="0"/>') + _style("Footer", "footer", q=False, ppr='<w:spacing w:after="0"/>')
           + '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
           '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:basedOn w:val="TableNormal"/><w:tblPr><w:tblBorders>'
           + "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="A6A6A6"/>' for s in ("top", "left", "bottom", "right", "insideH", "insideV")) + '</w:tblBorders></w:tblPr></w:style></w:styles>')

_NUMBERING = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {NS}>'
              '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/>'
              '<w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/></w:rPr></w:lvl></w:abstractNum>'
              '<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/><w:lvlJc w:val="left"/>'
              '<w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum>'
              '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
              '<w:num w:numId="3"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num></w:numbering>')