"""
Visual design for SQL for Everybody, kept out of streamlit_app.py so the markup is plain, testable Python.

Concept: an engineer's notebook. The page is graph paper (sand paper, a fine brown grid, an orange line every
fifth square). Every answer is a card that is stamped with how it was checked, because verification is what this
product is about. The stamp is the one memorable element; everything around it stays quiet.

Palette  sand #EADFC6, card #FAF4E4, ink #2A2118, orange #E8590C, deep orange #B3410A (text and buttons, 5:1 on the card)
Type     Young Serif for headings, IBM Plex Sans for the interface, IBM Plex Mono only for real code
Rules    hard offset shadow on answer cards only; radii vary by role (cards 2px, buttons 6px, chips pill);
         no entrance animations; visible keyboard focus; reduced motion respected

Everything that comes from a user, a file or a model is passed through html.escape before it reaches markup.
"""

from __future__ import annotations

import html
import re

PRODUCT_NAME = "SQL for Everybody"

FONTS_IMPORT = ("@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500"
                "&family=IBM+Plex+Sans:wght@400;500;600&family=Young+Serif&display=swap');")

THEME_CSS = r"""
:root{
  --paper:#EADFC6; --card:#FAF4E4; --ink:#2A2118; --muted:#6A5842;
  --orange:#E8590C; --orange-deep:#B3410A; --red:#8F2D1B; --green:#2F6B3C;
  --rule:rgba(106,88,66,.15); --rule-major:rgba(232,89,12,.24);
  --serif:"Young Serif",Georgia,"Times New Roman",serif;
  --sans:"IBM Plex Sans",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  --mono:"IBM Plex Mono",ui-monospace,Menlo,Consolas,monospace;
}
html,body,.stApp{font-family:var(--sans);color:var(--ink);}

/* ---- the sheet: graph paper, fine grid with an orange line every fifth square, plus a little grain ---- */
.stApp{
  background-color:var(--paper);
  background-image:
    linear-gradient(var(--rule-major) 1px,transparent 1px),
    linear-gradient(90deg,var(--rule-major) 1px,transparent 1px),
    linear-gradient(var(--rule) 1px,transparent 1px),
    linear-gradient(90deg,var(--rule) 1px,transparent 1px);
  background-size:120px 120px,120px 120px,24px 24px,24px 24px;
  background-position:-1px -1px,-1px -1px,-1px -1px,-1px -1px;
}
.stApp::after{
  content:"";position:fixed;inset:0;pointer-events:none;z-index:0;opacity:.5;mix-blend-mode:multiply;
  background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 .42  0 0 0 0 .32  0 0 0 0 .18  0 0 0 .10 0'/></filter><rect width='100%25' height='100%25' filter='url(%23n)'/></svg>");
}
header[data-testid="stHeader"]{background:transparent;}
/* NB: 'footer' hides Streamlit's own footer, so never use a <footer> element in our markup */
#MainMenu,footer,[data-testid="stToolbar"],[data-testid="stDecoration"],.stAppDeployButton{display:none !important;}
.block-container{max-width:860px;padding:2.2rem 1.6rem 7rem;}
[data-testid="stBottom"],[data-testid="stBottom"]>div{background:transparent !important;}

/* ---- drawer (sidebar) ---- */
[data-testid="stSidebar"]{background:var(--card);border-right:1.5px solid var(--ink);}
[data-testid="stSidebar"]>div:first-child{background:transparent;}
[data-testid="stSidebar"] .block-container{padding-top:1.4rem;}
.dp-side-title{font-family:var(--serif);font-size:1.15rem;margin:1.1rem 0 .35rem;color:var(--ink);}
.dp-side-title:first-child{margin-top:0;}
.dp-small{font-size:.84rem;line-height:1.5;color:var(--muted);margin:.2rem 0 .6rem;}

/* ---- headings and hero ---- */
h1,h2,h3{font-family:var(--serif);font-weight:400;letter-spacing:-.005em;color:var(--ink);}
.dp-hero{margin:.2rem 0 1.5rem;}
.dp-brand{display:flex;align-items:center;gap:.8rem;}
.dp-mark{position:relative;width:30px;height:30px;border:2px solid var(--orange-deep);border-radius:2px;flex:none;}
.dp-mark::before,.dp-mark::after{content:"";position:absolute;background:var(--orange-deep);}
.dp-mark::before{left:50%;top:-7px;bottom:-7px;width:2px;transform:translateX(-50%);}
.dp-mark::after{top:50%;left:-7px;right:-7px;height:2px;transform:translateY(-50%);}
.dp-title{font-family:var(--serif);font-size:clamp(2.1rem,5vw,3.1rem);line-height:1.05;margin:0;color:var(--ink);}
.dp-lead{font-size:1.06rem;line-height:1.65;max-width:60ch;margin:.85rem 0 0;color:var(--ink);}

/* ---- empty state ---- */
.dp-empty{border:1.5px dashed var(--ink);background:rgba(250,244,228,.78);border-radius:2px;padding:1.2rem 1.4rem;margin:0 0 1.2rem;}
.dp-empty h2{font-size:1.35rem;margin:0 0 .35rem;}
.dp-empty p{margin:.2rem 0;max-width:62ch;line-height:1.6;}

/* ---- answer card, the stamped page ---- */
.dp-card{background:var(--card);border:1.5px solid var(--ink);border-radius:2px;box-shadow:5px 5px 0 var(--ink);
  padding:1.1rem 1.35rem 1rem;margin:0 0 .8rem;position:relative;z-index:1;}
.dp-q{display:flex;justify-content:space-between;align-items:baseline;gap:1rem;padding-bottom:.7rem;margin-bottom:.85rem;
  border-bottom:1.5px dashed rgba(42,33,24,.35);}
.dp-qtext{font-family:var(--serif);font-size:1.2rem;line-height:1.32;}
.dp-chip{font-size:.78rem;border:1px solid var(--ink);border-radius:999px;padding:.05rem .65rem;white-space:nowrap;background:var(--paper);}
.dp-a{font-size:1.02rem;line-height:1.7;}
.dp-a p{margin:.15rem 0 .75rem;max-width:68ch;}
.dp-fig{margin:.4rem 0 .9rem;}
.dp-fig img{display:block;max-width:100%;height:auto;border:1px solid var(--rule);background:#FFFDF6;}
.dp-meta{display:flex;flex-wrap:wrap;gap:.9rem;align-items:center;margin-top:.5rem;}
.dp-stamp{display:inline-flex;flex-direction:column;border:2px solid var(--orange-deep);color:var(--orange-deep);
  border-radius:3px;padding:.12rem .75rem .2rem;transform:rotate(-1.6deg);font-family:var(--serif);font-size:1.08rem;line-height:1.2;
  background:rgba(232,89,12,.06);}
.dp-stamp small{font-family:var(--sans);font-size:.76rem;font-weight:500;color:var(--muted);}
.dp-stamp--no{border-color:var(--red);color:var(--red);background:rgba(143,45,27,.05);}
.dp-offer{font-size:.95rem;margin:.1rem 0 .5rem;position:relative;z-index:1;}
.dp-flag{font-size:.86rem;color:var(--red);max-width:48ch;line-height:1.45;}

/* ---- notices ---- */
.dp-note{border:1.5px solid var(--ink);border-left-width:6px;background:var(--card);border-radius:2px;padding:.7rem 1rem;margin:.5rem 0 1rem;position:relative;z-index:1;}
.dp-note b{display:block;margin-bottom:.15rem;font-weight:600;}
.dp-note span{font-size:.94rem;line-height:1.55;}
.dp-note--info{border-left-color:var(--orange);}
.dp-note--warn{border-left-color:#C98A00;}
.dp-note--error{border-left-color:var(--red);}

/* ---- file summary in the drawer ---- */
.dp-facts{display:flex;gap:1.3rem;margin:.4rem 0 .5rem;}
.dp-fact b{font-family:var(--serif);font-weight:400;font-size:1.5rem;display:block;line-height:1.1;}
.dp-fact span{font-size:.8rem;color:var(--muted);}
.dp-schema{width:100%;border-collapse:collapse;font-size:.84rem;margin:.3rem 0 .4rem;}
.dp-schema td{padding:.22rem .3rem;border-bottom:1px solid var(--rule);vertical-align:baseline;}
.dp-schema td:first-child{font-family:var(--mono);font-size:.78rem;word-break:break-all;}
.dp-kind{font-size:.72rem;border:1px solid var(--muted);border-radius:999px;padding:0 .5rem;color:var(--muted);white-space:nowrap;}

/* ---- native widgets, restyled ---- */
.stButton>button,.stDownloadButton>button,[data-testid="stBaseButton-secondary"]{
  font-family:var(--sans);font-weight:500;color:var(--ink);background:var(--card);border:1.5px solid var(--ink);border-radius:999px;
  padding:.35rem 1rem;transition:background .12s ease,border-color .12s ease,transform .12s ease;}
.stButton>button:hover,.stDownloadButton>button:hover,[data-testid="stBaseButton-secondary"]:hover{background:#FFF1D6;border-color:var(--orange-deep);color:var(--ink);}
.stButton>button:active,.stDownloadButton>button:active{transform:translateY(1px);}
.stButton>button[kind="primary"],[data-testid="stBaseButton-primary"]{background:var(--orange-deep);color:#FFF8EA;border-radius:6px;}
.stButton>button[kind="primary"]:hover,[data-testid="stBaseButton-primary"]:hover{background:#9A3708;color:#FFF8EA;}
*:focus-visible{outline:3px solid var(--orange-deep) !important;outline-offset:2px;}
[data-baseweb="input"],[data-baseweb="base-input"],[data-baseweb="select"]>div,[data-baseweb="textarea"]{
  border:1.5px solid var(--ink) !important;border-radius:4px !important;background:var(--card) !important;}
[data-testid="stChatInput"]{background:var(--card);border:1.5px solid var(--ink);border-radius:6px;}
[data-testid="stChatInput"] textarea{font-family:var(--sans);}
[data-testid="stFileUploaderDropzone"]{background:var(--card);border:2px dashed var(--orange-deep);border-radius:3px;}
[data-testid="stExpander"]{background:var(--card);border:1.5px solid var(--ink) !important;border-radius:2px;margin-bottom:1.6rem;position:relative;z-index:1;}
[data-testid="stExpander"] summary{font-weight:500;}
[data-testid="stAlert"]{background:var(--card);border:1.5px solid var(--ink);border-left:6px solid var(--orange);border-radius:2px;}
pre,[data-testid="stCode"] pre,code{font-family:var(--mono) !important;font-size:.82rem;}
[data-testid="stCode"] pre{background:#F2E9D1 !important;border:1px solid var(--rule);border-radius:2px;}
[data-testid="stCaptionContainer"]{color:var(--muted);}
[data-testid="stSpinner"]{color:var(--ink);}

@media (max-width:640px){
  .block-container{padding:1.4rem 1rem 7rem;}
  .dp-card{box-shadow:3px 3px 0 var(--ink);padding:.95rem 1rem .85rem;}
  .dp-q{flex-direction:column;gap:.5rem;}
  .dp-lead{font-size:1rem;}
}
@media (prefers-reduced-motion:reduce){*{transition:none !important;animation:none !important;}}
"""


def theme_style_block() -> str:
    return f"<style>{FONTS_IMPORT}{THEME_CSS}</style>"


# ------------------------------------------------------------------ builders (all dynamic text is escaped)
def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def paragraphs_html(text: str) -> str:
    """Escaped text, blank lines become paragraphs, single newlines become line breaks."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text or "") if b.strip()]
    return "".join(f"<p>{esc(b).replace(chr(10), '<br>')}</p>" for b in blocks) or "<p></p>"


def hero_html() -> str:
    return ('<div class="dp-hero"><div class="dp-brand"><div class="dp-mark" aria-hidden="true"></div>'
            f'<h1 class="dp-title">{esc(PRODUCT_NAME)}</h1></div>'
            '<p class="dp-lead">Upload a spreadsheet and ask a question in plain English. You get the answer, the SQL '
            'behind it, and a note on how it was checked. Want a picture? Say yes and it becomes a chart. '
            'Your file is only ever read, never changed.</p></div>')


def side_title_html(text: str) -> str:
    return f'<div class="dp-side-title">{esc(text)}</div>'


def small_html(text: str) -> str:
    return f'<p class="dp-small">{esc(text)}</p>'


def empty_state_html(title: str, body: str) -> str:
    return f'<div class="dp-empty"><h2>{esc(title)}</h2><p>{esc(body)}</p></div>'


def notice_html(kind: str, title: str, body: str) -> str:
    kind = kind if kind in ("info", "warn", "error") else "info"
    role = "alert" if kind == "error" else "status"
    return f'<div class="dp-note dp-note--{kind}" role="{role}"><b>{esc(title)}</b><span>{esc(body)}</span></div>'


def facts_html(rows: int, columns: int) -> str:
    return (f'<div class="dp-facts"><div class="dp-fact"><b>{rows:,}</b><span>rows</span></div>'
            f'<div class="dp-fact"><b>{columns}</b><span>columns</span></div></div>')


def schema_html(columns: list[dict], limit: int = 30) -> str:
    rows = "".join(f'<tr><td>{esc(c["name"])}</td><td><span class="dp-kind">{esc(c["kind"])}</span></td></tr>' for c in columns[:limit])
    extra = f'<p class="dp-small">and {len(columns) - limit} more columns</p>' if len(columns) > limit else ""
    return f'<table class="dp-schema" aria-label="Columns in your file">{rows}</table>{extra}'


def stamp_html(status: str, attempts: int, retried: bool) -> str:
    if status == "done":
        sub = "1 attempt, read-only" if attempts <= 1 else f"{attempts} attempts, read-only"
        head = "Checked after a retry" if retried else "Checked"
        return f'<span class="dp-stamp">{esc(head)}<small>{esc(sub)}</small></span>'
    return '<span class="dp-stamp dp-stamp--no">Couldn\'t answer<small>nothing was invented</small></span>'


def answer_card_html(question: str, answer: str, status: str, attempts: int, dataset_label: str,
                     chart_b64: str | None = None, narration_warning: str | None = None) -> str:
    chart = ""
    if chart_b64 and re.fullmatch(r"[A-Za-z0-9+/=]+", chart_b64):
        chart = f'<figure class="dp-fig"><img alt="Chart answering: {esc(question)}" src="data:image/png;base64,{chart_b64}"></figure>'
    flag = f'<span class="dp-flag">{esc(narration_warning)}</span>' if narration_warning else ""
    return ('<article class="dp-card">'
            f'<header class="dp-q"><span class="dp-qtext">{esc(question)}</span><span class="dp-chip">{esc(dataset_label)}</span></header>'
            f'<div class="dp-a">{paragraphs_html(answer)}</div>{chart}'
            f'<div class="dp-meta">{stamp_html(status, attempts, attempts > 1)}{flag}</div></article>')


def chart_offer_html(kind: str) -> str:
    what = "a line chart of the trend" if kind == "line" else "a bar chart"
    return f'<p class="dp-offer">This result can be shown as {what}. Would you like to see it?</p>'
