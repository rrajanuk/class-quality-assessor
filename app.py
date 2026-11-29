"""Class Quality Assessor: one Streamlit page. Run with `streamlit run app.py`."""
from __future__ import annotations

from html import escape

import altair as alt
import pandas as pd
import streamlit as st

from src import ingest, pipeline, report, usage
from src.common import VIDEO_EXTS
from src.env import load_env
from src.example import sample_result

load_env()

GRADE_COLOURS = {"Excellent": "#0B6B5E", "Good": "#2F6FB5", "Average": "#B7791F", "Poor": "#B3261E"}
GATE_ICON = {"pass": "✓", "fail": "✕", "warning": "!", "not_judged": "–"}
GATE_WORD = {"pass": "Pass", "fail": "Fail", "warning": "Warning", "not_judged": "Not judged"}
GATE_TIP = {
    "pass": "This check passed.",
    "fail": "This check failed, which limits the grade.",
    "warning": "A warning is shown for your attention. It does not lower the grade.",
    "not_judged": "This check could not be made on this recording, so it does not count either way.",
}
KEY_HELP = ("This demo includes 5 free AI reviews. After that, paste your own Anthropic API key to keep the AI "
            "review on. Your key is used only for this assessment and is never saved.")
VTT_HELP = "If your recording came with a transcript file, add it for more accurate counts of who spoke."
HOW_IT_WORKS = [
    ("1", "Measure the class", "Camera, lighting, sound, talk time, questions and key phrases are measured on "
                              "this server. The recording never leaves it."),
    ("2", "Rules set the grade", "Four compliance checks and a short rubric decide Poor, Average, Good or "
                                "Excellent. Every score points to a timestamp."),
    ("3", "AI explains and coaches", "An AI reads a few short, name-redacted excerpts, gives a second opinion "
                                    "and writes the coaching points."),
]

st.set_page_config(page_title="Class Quality Assessor", page_icon="🎓", layout="wide")

# One spacing scale (8 / 16 / 24 / 32 px) and one type scale for the whole page.
st.markdown("""<style>
:root{--bg:#F4F6F9;--card:#FFFFFF;--line:#DDE2EA;--ink:#16202E;--ink2:#4B5868;--accent:#2F4BD8;
--ok:#0B6B5E;--warn:#B7791F;--bad:#B3261E;--none:#8A94A3}
.block-container{max-width:1100px;padding:32px 16px 32px}
#MainMenu,footer,header[data-testid="stHeader"],[data-testid="stToolbar"],[data-testid="stDecoration"],
[data-testid="stStatusWidget"],.stDeployButton,.stAppDeployButton{display:none!important}
[data-testid="stHeaderActionElements"],h1 a,h2 a,h3 a,h4 a{display:none!important}
html,body,.stApp{color:var(--ink);background:var(--bg)}
h1{font-size:28px!important;font-weight:700!important;padding:0!important;margin:0 0 8px!important;letter-spacing:-.01em}
h3{font-size:18px!important;font-weight:700!important;padding:0!important;margin:0 0 8px!important}
p,li{font-size:15px;line-height:1.5}
[class*="st-key-card"]{background:var(--card);border:1px solid var(--line)!important;border-radius:14px!important;padding:24px!important}
[data-baseweb="input"],[data-baseweb="base-input"]{border-color:var(--line)!important;background:#fff!important}
[data-testid="stFileUploaderDropzone"]{background:#fff;border:1px dashed var(--line);border-radius:8px}
[data-testid="stExpander"] details{border:0!important;background:transparent}
[data-testid="stExpander"] summary{padding:0 0 0 56px!important;min-height:24px!important;color:var(--accent);font-size:13px}
[data-testid="stExpander"] summary p{font-size:13px}
[data-testid="stExpander"] summary:hover{color:var(--ink)}
[data-testid="stExpanderDetails"]{padding:8px 0 8px 56px!important}
.st-key-other_tutor [data-testid="stExpander"] summary,.st-key-other_kids [data-testid="stExpander"] summary,
.st-key-other_tutor [data-testid="stExpanderDetails"],.st-key-other_kids [data-testid="stExpanderDetails"]{padding-left:0!important}
.sub{color:var(--ink2);font-size:15px;margin:0}
.small{color:var(--ink2);font-size:13px;line-height:1.45}
.eyebrow{font-size:12px;font-weight:700;letter-spacing:.08em;color:var(--ink2);text-transform:uppercase}
.section{font-size:18px;font-weight:700;margin:16px 0 0}
.grid{display:grid;gap:16px;align-items:stretch}
.g3{grid-template-columns:repeat(3,minmax(0,1fr))}.g4{grid-template-columns:repeat(4,minmax(0,1fr))}
.box{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;min-width:0;overflow-wrap:anywhere}
.hdr{display:grid;grid-template-columns:auto minmax(0,1fr) 260px;gap:32px;align-items:center}
.badge{display:inline-block;margin-top:8px;padding:8px 24px;border-radius:12px;color:#fff;font-size:34px;font-weight:700;line-height:1.2}
.summary{font-size:19px;line-height:1.4;font-weight:600;overflow-wrap:anywhere}
.metaline{color:var(--ink2);font-size:13px;margin-top:8px}
.srow{display:flex;justify-content:space-between;gap:16px;padding:8px 0;border-bottom:1px solid var(--line);font-size:14px}
.srow:last-child{border-bottom:0}.srow b{font-size:16px;white-space:nowrap}
.note{border-radius:8px;padding:8px 16px;font-size:14px;margin-top:8px;border:1px solid var(--line);background:#F4F6F9;color:var(--ink)}
.note.warn{background:#FFF7E0;border-color:#EBD08A}
.note.err{background:#fff;border-left:4px solid var(--warn)}
.gate{display:flex;gap:16px;align-items:flex-start}
.dot{flex:0 0 28px;width:28px;height:28px;border-radius:50%;color:#fff;font-weight:700;font-size:15px;
display:flex;align-items:center;justify-content:center}
.dot.pass{background:var(--ok)}.dot.warning{background:var(--warn)}.dot.fail{background:var(--bad)}.dot.not_judged{background:var(--none)}
.gname{font-weight:700;font-size:14px;line-height:1.3}
.crit{display:grid;grid-template-columns:40px minmax(0,1fr);gap:16px;padding:16px 0 0;border-top:1px solid var(--line);margin-top:8px}
.crit.first{border-top:0;margin-top:0;padding-top:8px}
.cscore{font-weight:700;font-size:16px;font-variant-numeric:tabular-nums}
.cname{font-weight:700;font-size:15px}
.cline{color:var(--ink2);font-size:14px;line-height:1.45;overflow-wrap:anywhere}
.ts{font-family:ui-monospace,Consolas,monospace;font-size:12.5px;color:var(--ink);background:#EEF1F6;border-radius:4px;padding:1px 6px;margin-right:4px;white-space:nowrap}
.tag{display:inline-block;font-size:12px;font-weight:700;color:var(--accent);border:1px solid var(--accent);border-radius:999px;padding:0 8px;margin-left:8px;vertical-align:middle}
.stat b{display:block;font-size:28px;line-height:1.1}.stat span{color:var(--ink2);font-size:13px}
.stat{background:#F4F6F9;border-radius:8px;padding:16px;min-width:0}
.coach .ts{font-size:14px;font-weight:700;background:transparent;padding:0}
.coach p{margin:8px 0 0;font-size:14px}
.band{background:#16202E;color:#fff;border-radius:14px;padding:24px;margin-top:8px}
.band .eyebrow{color:#B9C2D0}.band p{color:#fff;font-size:16px;margin:8px 0 0}
.chips{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:8px}
.chip{font-size:13px;border:1px solid var(--line);border-radius:999px;padding:4px 12px;color:var(--ink2);background:#fff;white-space:nowrap}
.chip.done{color:var(--ok);border-color:var(--ok)}.chip.running{color:var(--accent);border-color:var(--accent);font-weight:700}
.chip.failed,.chip.skipped{color:var(--warn);border-color:var(--warn)}
.step b{display:inline-flex;width:28px;height:28px;border-radius:50%;background:var(--accent);color:#fff;align-items:center;justify-content:center;margin-right:8px}
.step .t{font-weight:700;font-size:15px}.step p{margin:8px 0 0;font-size:14px;color:var(--ink2)}
.foot{text-align:center;color:var(--ink2);font-size:13px;margin-top:32px}
.banner{background:#EEF1FD;border:1px solid #C9D2F6;border-radius:8px;padding:8px 16px;font-weight:700;color:var(--accent)}
@media (max-width:760px){
.g3,.g4{grid-template-columns:1fr}.g3.keep{grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}.keep .stat{padding:8px}.hdr{grid-template-columns:1fr;gap:16px}
[class*="st-key-card"]{padding:16px!important}.block-container{padding-top:16px}
}
</style>""", unsafe_allow_html=True)


def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def notice(text: str, kind: str = "") -> None:
    """One plain sentence in a card: 'warn' for the language notice, 'err' for something that went wrong."""
    html(f"<div class='note {kind}'>{escape(text)}</div>")


def plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# ---------------------------------------------------------------- header

head_l, head_r = st.columns([3, 2], vertical_alignment="bottom")
with head_l:
    st.title("Class Quality Assessor")
    html("<p class='sub'>Upload a class recording and get a grade, the evidence behind it, and what to coach next.</p>")
with head_r:
    if st.button("Optional: use your own Anthropic API key", type="tertiary", help=KEY_HELP):
        st.session_state["show_key"] = not st.session_state.get("show_key", False)
if st.session_state.get("show_key"):
    st.text_input("Your Anthropic API key", type="password", key="user_key", help=KEY_HELP, placeholder="sk-ant-...")
    html(f"<div class='small'>{escape(KEY_HELP)}</div>")


# ---------------------------------------------------------------- input

def chips(state: dict[str, str], estimate: str = "") -> str:
    marks = {"done": "✓ ", "running": "● ", "failed": "! ", "skipped": "– ", "pending": ""}
    row = "".join(f"<span class='chip {state[k]}'>{marks[state[k]]}{escape(label)}</span>" for k, label in pipeline.STEPS)
    return f"<div class='chips'>{row}</div>" + (f"<div class='small' style='margin-top:8px'>{escape(estimate)}</div>" if estimate else "")


def progress_ui(box, estimate: str):
    state = {k: "pending" for k, _ in pipeline.STEPS}

    def cb(step: str, status: str, detail: str = "") -> None:
        state[step] = status
        box.markdown(chips(state, estimate), unsafe_allow_html=True)
    cb(pipeline.STEPS[0][0], "running")
    return cb


with st.container(border=True, key="card_input"):
    in_l, in_r = st.columns(2, gap="medium")
    with in_l:
        upload = st.file_uploader("Class recording", type=[e.lstrip(".") for e in sorted(VIDEO_EXTS)],
                                  help=f"Up to {ingest.MAX_UPLOAD_MB} MB. For a larger file, paste a link instead.")
    with in_r:
        link = st.text_input("or paste a link", placeholder="https://drive.google.com/file/d/...",
                             help="A Google Drive share link or a direct link to a video file.")
        html(f"<div class='small'>Drive files must be shared as \"Anyone with the link\". "
             f"Uploads can be up to {ingest.MAX_UPLOAD_MB} MB.</div>")
    vtt_file = st.file_uploader("Platform transcript (.vtt), optional", type=["vtt"], help=VTT_HELP)
    run_l, run_r = st.columns([3, 1], vertical_alignment="center")
    use_llm = run_l.toggle("AI review (second opinion and coaching, from short name-redacted excerpts)", value=True,
                           help="Only a few short transcript excerpts with names replaced are sent. "
                                "No audio, video or images ever leave this server.")
    go = run_r.button("Assess class", type="primary", width="stretch")
    progress_box = st.empty()
    progress_box.markdown(f"<div class='small'>{escape(ingest.estimate_message(None))}</div>", unsafe_allow_html=True)

if go:
    for k in ("result", "example"):
        st.session_state.pop(k, None)
    if upload is None and not link.strip():
        st.session_state["result"] = {"error": "Choose a recording or paste a link first."}
    else:
        try:
            with st.spinner("Getting the recording..."):
                ing = ingest.from_upload(upload.name, upload) if upload is not None else ingest.from_link(link)
                if vtt_file is not None:
                    ingest.attach_transcript(ing, vtt_file)
            estimate = ingest.estimate_message(ingest.probe_duration(ing.path))
            st.session_state["result"] = pipeline.assess(
                ing, use_llm=use_llm, api_key=st.session_state.get("user_key", "").strip(),
                progress=progress_ui(progress_box, estimate))
        except ingest.IngestError as e:
            st.session_state["result"] = {"error": str(e)}
        except Exception as e:  # never a traceback on the page; the server log gets it
            from src.log import log_failure
            log_failure("page", e)
            st.session_state["result"] = {"error": "Something went wrong while reading that recording. "
                                                   "Please try again, or try another file."}
        progress_box.empty()


# ---------------------------------------------------------------- result page

def header_card(result: dict) -> None:
    meta, tutor, kids = result["meta"], result["tutor"], result["children"]
    bits = [report.duration_text(meta["duration_s"])]
    if meta.get("language_name"):
        bits.append(meta["language_name"])
    bits += [f"confidence {result['confidence']}", f"grade basis: {meta.get('grade_basis', 'rules only')}"]
    view = (meta.get("ai_view") or {}).get("grade")
    extra = ""
    if meta.get("language_warning"):
        extra += f"<div class='note warn'>{escape(meta['language_warning'])}</div>"
    if view and view != result["grade"]:
        extra += (f"<div class='metaline'>AI second opinion: {escape(view)} (from transcript only); "
                  "the grade above is based on measured evidence.</div>")
    kids_label = "" if kids.get("reliability") == report.PLATFORM else " (estimate)"
    rows = [("Tutor delivery", f"{tutor['score']}/{tutor['max']}"),
            (f"Children's experience{kids_label}", f"{kids['score']}/{kids['max']}"),
            ("Compliance", f"{report.gates_passed(result['gates'])} of {len(result['gates'])}")]
    with st.container(border=True, key="card_header"):
        html("<div class='hdr'>"
             f"<div><div class='eyebrow'>Grade</div><div class='badge' style='background:"
             f"{GRADE_COLOURS.get(result['grade'], '#4B5868')}'>{escape(result['grade'])}</div></div>"
             f"<div><div class='summary'>{escape(result['summary'])}</div>"
             f"<div class='metaline'>{escape(' · '.join(bits))}</div>{extra}</div>"
             "<div>" + "".join(f"<div class='srow'><span>{escape(a)}</span><b>{escape(b)}</b></div>" for a, b in rows)
             + "</div></div>")


def compliance_strip(gates: list[dict]) -> None:
    cards = []
    for g in gates:
        gs = report.gate_status(g)
        cards.append(f"<div class='box gate' title='{escape(GATE_WORD[gs] + ': ' + GATE_TIP[gs], quote=True)}'>"
                     f"<div class='dot {gs}'>{GATE_ICON[gs]}</div>"
                     f"<div><div class='gname'>{escape(g['name'])}</div>"
                     f"<div class='small'>{escape(g['evidence'])}</div></div></div>")
    html("<div class='section'>Compliance</div>")
    html(f"<div class='grid g4'>{''.join(cards)}</div>")


def evidence_line(e: dict) -> str:
    return f"<div class='cline'><span class='ts'>{escape(str(e['t']))}</span>{escape(e['note'])}</div>"


def criterion_row(c: dict, meta: dict, first: bool = False, full: bool = False) -> None:
    """One compact row. The rest of the evidence and the AI's view go in a Details expander,
    or straight under the row when full=True (inside the not-graded expander)."""
    ev = report.unique(c["evidence"])
    ai_line, ai_ev = report.ai_opinion(c, meta)
    ai = c.get("ai_score")
    tag = (f"<span class='tag' title='AI second opinion, from transcript only'>AI: {ai}/{c['max']}</span>"
           if ai is not None and abs(ai - c["score"]) >= 2 else "")
    html(f"<div class='crit{' first' if first else ''}'><div class='cscore'>{c['score']}/{c['max']}</div>"
         f"<div><span class='cname'>{escape(c['name'])}</span>{tag}{evidence_line(ev[0]) if ev else ''}</div></div>")
    more = "".join(evidence_line(e) for e in ev[1:])
    if ai_line:
        more += f"<div class='cline' style='margin-top:8px'><b>{escape(ai_line)}</b></div>"
        more += "".join(evidence_line(e) for e in report.unique(ai_ev))
    if not more:
        return
    if full:
        html(f"<div style='padding-left:56px'>{more}</div>")
    else:
        with st.expander("Details"):
            html(more)


def criteria_block(criteria: list[dict], meta: dict, key: str) -> None:
    graded = [c for c in criteria if report.counted(c)]
    other = [c for c in criteria if not report.counted(c)]
    for i, c in enumerate(graded):
        criterion_row(c, meta, first=i == 0)
    if other:
        with st.container(key=key):
            with st.expander("Other observations (not graded)"):
                html("<div class='small'>Shown for information. These do not count towards the grade.</div>")
                for i, c in enumerate(other):
                    criterion_row(c, meta, first=i == 0, full=True)


def tutor_panel(result: dict) -> None:
    tutor = result["tutor"]
    with st.container(border=True, key="card_tutor", height="stretch"):
        html(f"<h3>Tutor delivery <span class='small'>{tutor['score']}/{tutor['max']}</span></h3>")
        criteria_block(tutor["criteria"], result["meta"], "other_tutor")


def children_panel(result: dict) -> None:
    kids = result["children"]
    platform = kids.get("reliability") == report.PLATFORM
    low = kids.get("reliability") == "low"
    n, top2 = kids["distinct_speakers"], kids.get("top_two_turn_share")
    label = "From platform transcript" if platform else "Estimate"
    with st.container(border=True, key="card_kids", height="stretch"):
        html(f"<h3>Children's experience <span class='small'>{kids['score']}/{kids['max']}</span></h3>")
        html("<div class='small'>" + (escape(report.DEVICE_NOTE) if platform else
             "Estimate: tutor and child voices are told apart from the sound alone"
             + (", and on this recording they were hard to separate." if low else ".")) + "</div>")
        stats = [(f"{kids['talk_share']:.0%}", "talk share"),
                 (str(n), "child who spoke" if n == 1 else "children who spoke"),
                 (f"{top2:.0%}" if top2 is not None and n >= 2 else "–", "of turns to the top two")]
        html("<div class='grid g3 keep' style='margin:8px 0'>" + "".join(
            f"<div class='stat'><b>{escape(v)}</b><span>{escape(t)}<br>{label}</span></div>" for v, t in stats) + "</div>")
        dist = kids.get("turn_distribution") or []
        if n >= 2 and not low and len(dist) >= 2:
            html("<div class='cname' style='margin-top:8px'>Who got to talk</div>")
            df = pd.DataFrame({"Child": [report.speaker_name(d["speaker"]) for d in dist],
                               "Turns": [d["turns"] for d in dist]})
            chart = (alt.Chart(df).mark_bar(color="#2F4BD8", cornerRadiusEnd=4)
                     .encode(x=alt.X("Turns:Q", title="Turns", axis=alt.Axis(tickMinStep=1)),
                             y=alt.Y("Child:N", sort="-x", title=None, axis=alt.Axis(labelOverlap=False, labelLimit=120)),
                             tooltip=["Child", "Turns"])
                     .properties(height=alt.Step(28), background="#FFFFFF"))
            st.altair_chart(chart, width="stretch")
        elif low:
            html("<p class='cline'>The voices could not be told apart well enough to show who talked most.</p>")
        elif n == 1:
            html("<p class='cline'>One child's voice was picked out, so there is no comparison between children.</p>")
        else:
            html("<p class='cline'>No child's voice was picked out in this recording.</p>")
        if kids.get("trend"):
            html(f"<p class='cline'>{escape(kids['trend'])}</p>")
        criteria_block(kids.get("criteria", []), result["meta"], "other_kids")


def coaching(points: list[dict]) -> None:
    html("<div class='section'>Three things to coach next</div>")
    if not points:
        html("<div class='box small'>No coaching points for this class: nothing scored low enough to need one.</div>")
        return
    html("<div class='grid g3'>" + "".join(
        f"<div class='box coach'><span class='ts'>{escape(str(p['t']))}</span>"
        f"<p><b>What happened:</b> {escape(p['what_happened'])}</p>"
        f"<p><b>Try instead:</b> {escape(p['try_instead'])}</p></div>" for p in points[:3]) + "</div>")


def render(result: dict, example: bool = False) -> None:
    meta = result["meta"]
    status = meta.get("ai_status")
    if status == "quota_exhausted":
        notice(usage.LIMIT_MESSAGE)
    elif status == "failed":
        notice(f"{meta.get('ai_note', 'The AI review could not run.')} The rules-based result is shown.", "err")
    elif status == "no_key":
        notice("The AI review is off because no API key is set. The rules-based result is shown.")
    header_card(result)
    compliance_strip(result["gates"])
    html("<div style='height:8px'></div>")
    left, right = st.columns(2, gap="medium")
    with left:
        tutor_panel(result)
    with right:
        children_panel(result)
    coaching(result["coaching_points"])
    note = result.get("reviewer_note") or ("A written reviewer note comes with the AI review, "
                                           "which did not run for this assessment.")
    html(f"<div class='band'><div class='eyebrow'>Reviewer note</div><p>{escape(note)}</p></div>")
    html("<div style='height:8px'></div>")
    d1, d2, _ = st.columns([1, 1, 2])
    name = "example-class-assessment" if example else "class-assessment"
    d1.download_button("Download PDF report", report.to_pdf(result), f"{name}.pdf", "application/pdf", width="stretch")
    d2.download_button("Download JSON", report.to_json(result), f"{name}.json", "application/json", width="stretch")
    html("<div class='small'>" + ("This example uses made-up data. No recording was processed." if example else
         "Privacy: the recording, any transcript file and everything derived from them have been deleted from this server.")
         + "</div>")


def how_it_works() -> None:
    html("<div class='section'>How it works</div>")
    html("<div class='grid g3'>" + "".join(
        f"<div class='box step'><b>{n}</b><span class='t'>{escape(t)}</span><p>{escape(body)}</p></div>"
        for n, t, body in HOW_IT_WORKS) + "</div>")
    html("<div style='height:8px'></div>")
    if st.button("See an example report"):
        st.session_state["example"] = True
        st.rerun()


result = st.session_state.get("result")
if result and "error" in result:
    notice(result["error"], "err")
    result = None

if st.session_state.get("example"):
    ex_l, ex_r = st.columns([3, 1], vertical_alignment="center")
    ex_l.markdown("<div class='banner'>Example report with made-up data</div>", unsafe_allow_html=True)
    if ex_r.button("Close example", width="stretch"):
        st.session_state.pop("example", None)
        st.rerun()
    render(sample_result(), example=True)
elif result:
    render(result)
else:
    how_it_works()

html(f"<div class='foot'>{escape(report.FOOTER)}</div>")
