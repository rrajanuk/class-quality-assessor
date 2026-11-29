"""Class Quality Assessor: one Streamlit page. Run with `streamlit run app.py`."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from src import ingest, pipeline, report, usage
from src.env import load_env
from src.common import VIDEO_EXTS

load_env()

GRADE_COLOURS = {"Excellent": "#1b7f4c", "Good": "#2f6fb5", "Average": "#b7791f", "Poor": "#b83232"}
STEP_ICONS = {"pending": "⚪", "running": "⏳", "done": "✅", "skipped": "➖", "failed": "⚠️"}

st.set_page_config(page_title="Class Quality Assessor", page_icon="🎓", layout="wide")
st.markdown("""<style>
.grade{display:inline-block;padding:.2em .8em;border-radius:.5em;color:#fff;font-size:2.2rem;font-weight:700}
.card{border:1px solid rgba(128,128,128,.35);border-radius:.6rem;padding:.7rem .9rem;height:100%}
.pass{border-left:6px solid #1b7f4c}.fail{border-left:6px solid #b83232}.warning{border-left:6px solid #b7791f}.not_judged{border-left:6px solid #888}
.small{font-size:.85rem;opacity:.8}
</style>""", unsafe_allow_html=True)

st.title("Class Quality Assessor")
st.write("Upload an online class recording, or paste a link. You get a grade (Poor, Average, Good or Excellent) "
         "with timestamped evidence and coaching points.")
with st.expander("Use your own API key"):
    st.text_input("API key (used for this session only, never stored)", type="password", key="user_key")


# ---------------------------------------------------------------- input

with st.container(border=True):
    tab_up, tab_link = st.tabs(["Upload a file", "Paste a link"])
    with tab_up:
        upload = st.file_uploader("Class recording", type=[e.lstrip(".") for e in sorted(VIDEO_EXTS)],
                                  label_visibility="collapsed")
        st.caption(f"Maximum upload size: {ingest.MAX_UPLOAD_MB} MB. For larger files, use the \"Paste a link\" tab.")
    with tab_link:
        link = st.text_input("Google Drive share link or direct video link",
                             placeholder="https://drive.google.com/file/d/...")
        st.caption('Drive files must be shared as "Anyone with the link".')
    use_llm = st.toggle("AI review of short, name-redacted transcript excerpts", value=True,
                        help="Only a few short excerpts with names replaced are sent. No audio, video or images ever leave this server.")
    go = st.button("Assess class", type="primary")
    st.caption(ingest.estimate_message(None))


def _progress_ui():
    box = st.empty()
    state = {k: ("pending", "") for k, _ in pipeline.STEPS}

    def draw() -> None:
        box.markdown("\n\n".join(
            f"{STEP_ICONS[state[k][0]]} {label}" + (f" <span class='small'>{state[k][1]}</span>" if state[k][1] else "")
            for k, label in pipeline.STEPS), unsafe_allow_html=True)

    def cb(step: str, status: str, detail: str = "") -> None:
        state[step] = (status, detail if status in ("skipped", "failed") else "")
        draw()
    draw()
    return cb


if go:
    st.session_state.pop("result", None)
    try:
        with st.spinner("Getting the recording..."):
            if upload is not None:
                ing = ingest.from_upload(upload.name, upload)
            elif link.strip():
                ing = ingest.from_link(link)
            else:
                st.warning("Choose a file or paste a link first.")
                st.stop()
        st.info(ingest.estimate_message(ingest.probe_duration(ing.path)))
        result = pipeline.assess(ing, use_llm=use_llm, api_key=st.session_state.get("user_key", "").strip(),
                                 progress=_progress_ui())
        st.session_state["result"] = result
    except ingest.IngestError as e:
        st.error(str(e))

result = st.session_state.get("result")
if result and "error" in result:
    st.error(result["error"])
    result = None
if not result:
    st.caption("Built for the Humaniti AI Build Challenge")
    st.stop()


# ---------------------------------------------------------------- result

meta, tutor, kids = result["meta"], result["tutor"], result["children"]
status = meta.get("ai_status")
if status == "quota_exhausted":
    st.info(usage.LIMIT_MESSAGE)
elif status == "failed":
    st.info(f"{meta.get('ai_note', 'The AI review could not run.')} The rules-based result is shown.")
elif status == "no_key":
    st.info("The AI review is off because no API key is set. The rules-based result is shown.")

passed = report.gates_passed(result["gates"])
c1, c2 = st.columns([1, 3])
c1.markdown(f"<span class='grade' style='background:{GRADE_COLOURS.get(result['grade'], '#555')}'>{result['grade']}</span>",
            unsafe_allow_html=True)
c2.markdown(f"**{result['summary']}**")
if report.ai_view_line(result):
    c2.markdown(report.ai_view_line(result))
c2.caption(f"Duration {meta['duration_s'] // 60} min · confidence {result['confidence']} · "
           f"layers: {', '.join(meta['layers_used'])} · grade basis: {meta.get('grade_basis', 'rules only')}")
m1, m2, m3 = st.columns(3)
m1.metric("Tutor delivery", f"{tutor['score']}/{tutor['max']}")
m2.metric("Children's experience (estimate)", f"{kids['score']}/{kids['max']}")
m3.metric("Compliance gates passed", f"{passed}/{len(result['gates'])}")

st.subheader("Compliance")
GATE_ICON = {"pass": "✔", "fail": "✖", "warning": "⚠", "not_judged": "–"}
for col, g in zip(st.columns(len(result["gates"])), result["gates"]):
    gs = report.gate_status(g)
    col.markdown(f"<div class='card {gs}'><b>{GATE_ICON[gs]} {g['name']}</b>"
                 f"<br><span class='small'>{report.STATUS_LABEL[gs].capitalize()}"
                 f"{' at ' + g['t'] if g.get('t') and gs != 'pass' else ''}: {g['evidence']}</span></div>", unsafe_allow_html=True)
st.caption("A warning is shown for your attention and does not lower the grade. \"Not judged\" means the check could not be made.")

left, right = st.columns(2)
with left:
    st.subheader("Tutor delivery")
    for c in tutor["criteria"]:
        by_ai = c.get("rules_score") is not None  # only when AI_AFFECTS_GRADE replaced the rules' score
        with st.container(border=True):
            st.markdown(f"**{c['name']}** · {c['score']}/{c['max']}" + (" · :blue-badge[AI judgement]" if by_ai else ""))
            for e in c["evidence"]:
                st.markdown(f"`{e['t']}` {e['note']}")
            line, ai_ev = report.ai_opinion(c, meta)
            if line and not by_ai:
                st.caption(line)
                for e in ai_ev:
                    st.caption(f"`{e['t']}` {e['note']}")
with right:
    st.subheader("Children's experience")
    st.caption("Estimate: tutor and child voices are separated approximately.")
    top2 = kids.get("top_two_turn_share")
    st.markdown(f"Children spoke **{kids['talk_share']:.0%}** of the time · **{kids['distinct_speakers']}** children heard"
                + (f" · top two had **{top2:.0%}** of turns" if top2 is not None else ""))
    if kids["turn_distribution"]:
        df = pd.DataFrame(kids["turn_distribution"]).set_index("speaker")[["turns"]]
        st.bar_chart(df, y="turns", x_label="Who got to talk", y_label="Turns")
    if kids.get("trend"):
        st.markdown(kids["trend"])
    for c in kids["criteria"]:
        with st.container(border=True):
            st.markdown(f"**{c['name']}** · {c['score']}/{c['max']}")
            for e in c["evidence"]:
                st.markdown(f"`{e['t']}` {e['note']}")

st.subheader("Three things to coach next")
for col, p in zip(st.columns(max(1, len(result["coaching_points"]))), result["coaching_points"]):
    col.markdown(f"<div class='card'><b>{p['t']}</b><br>{p['what_happened']}<br><br><i>Try instead:</i> {p['try_instead']}</div>",
                 unsafe_allow_html=True)

st.subheader("Reviewer note")
if result["reviewer_note"]:
    st.markdown(f"> {result['reviewer_note']}")
else:
    st.caption("A written reviewer note comes with the AI review, which did not run for this assessment.")

d1, d2, _ = st.columns([1, 1, 3])
d1.download_button("Download PDF report", report.to_pdf(result), "class-assessment.pdf", "application/pdf")
d2.download_button("Download JSON", report.to_json(result), "class-assessment.json", "application/json")
st.caption("Privacy: the recording and everything derived from it has been deleted from this server.")
st.caption("Built for the Humaniti AI Build Challenge")
