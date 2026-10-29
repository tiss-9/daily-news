from __future__ import annotations
import io
import base64
from . import storage
import re
from urllib.parse import urlparse, parse_qs, unquote
import streamlit as st
import source_store as store

st.set_page_config(page_title="Daily Briefing · Sources", layout="wide")
store.initialize_db()

_background_uri = "data:image/jpeg;base64," + base64.b64encode(
    (storage.PROJECT_ROOT / "web" / "assets" / "milky-way.jpg").read_bytes()
).decode("ascii")

st.markdown("""
<style>
:root {
  color-scheme: dark;
  --bg-deep: #050914;
  --bg-blue: #08172b;
  --glass: rgba(10, 24, 44, .58);
  --glass-raised: rgba(17, 35, 60, .72);
  --glass-hover: rgba(25, 51, 82, .82);
  --line: rgba(163, 207, 255, .20);
  --line-bright: rgba(81, 207, 255, .55);
  --text: #edf6ff;
  --text-soft: #b7c9df;
  --text-muted: #8ea5c0;
  --cyan: #32d9ff;
  --blue: #428bff;
  --violet: #9d7bff;
  --green: #28e0b0;
  --amber: #ffc66e;
  --red: #ff748e;
  --space-1: .25rem; --space-2: .5rem; --space-3: .75rem;
  --space-4: 1rem; --space-6: 1.5rem; --space-8: 2rem; --space-12: 3rem;
  --radius-sm: 6px; --radius-md: 10px; --radius-lg: 16px; --radius-xl: 22px; --radius-pill: 999px;
  --shadow-sm: 0 8px 24px rgba(0,0,0,.20);
  --shadow-md: 0 18px 48px rgba(0,0,0,.34);
  --shadow-lg: 0 28px 80px rgba(0,0,0,.48);
  --ease: 180ms ease-out;
}
html, body, [class*="css"] {
  font-family: Inter, "Segoe UI", Arial, sans-serif;
  font-variant-numeric: tabular-nums;
}
.stApp {
  color: var(--text);
  background:
    radial-gradient(ellipse at 72% 2%, rgba(25, 116, 255, .28), transparent 32%),
    radial-gradient(ellipse at 88% 22%, rgba(21, 204, 255, .16), transparent 24%),
    radial-gradient(ellipse at 14% 56%, rgba(53, 97, 210, .22), transparent 30%),
    radial-gradient(ellipse at 60% 88%, rgba(116, 57, 225, .16), transparent 30%),
    linear-gradient(145deg, #050914 0%, #071326 48%, #080b1a 100%);
  background-attachment: fixed;
  isolation: isolate;
}
/* Cosmic ambient background: CSS-only, so the app does not depend on a remote image. */
.stApp::before {
  content: ""; position: fixed; z-index: -2; inset: 0; pointer-events: none;
  background-image:
    radial-gradient(1px 1px at 8% 12%, rgba(255,255,255,.82) 50%, transparent 100%),
    radial-gradient(1px 1px at 19% 71%, rgba(190,225,255,.70) 50%, transparent 100%),
    radial-gradient(1.5px 1.5px at 32% 26%, rgba(255,255,255,.74) 50%, transparent 100%),
    radial-gradient(1px 1px at 46% 83%, rgba(130,195,255,.76) 50%, transparent 100%),
    radial-gradient(1px 1px at 61% 17%, rgba(255,255,255,.66) 50%, transparent 100%),
    radial-gradient(1.5px 1.5px at 76% 62%, rgba(255,255,255,.74) 50%, transparent 100%),
    radial-gradient(1px 1px at 88% 33%, rgba(172,212,255,.8) 50%, transparent 100%),
    radial-gradient(1px 1px at 94% 82%, rgba(255,255,255,.68) 50%, transparent 100%),
    radial-gradient(ellipse at 84% 8%, rgba(39,137,255,.19), transparent 38%),
    radial-gradient(ellipse at 74% 12%, rgba(33,218,255,.12), transparent 27%),
    radial-gradient(ellipse at 10% 86%, rgba(90,74,211,.14), transparent 35%);
  opacity: .9;
}
.stApp::after {
  content: ""; position: fixed; z-index: -1; inset: 0; pointer-events: none;
  background: linear-gradient(90deg, rgba(3,8,17,.18), transparent 42%, rgba(2,8,18,.10)),
    radial-gradient(ellipse at center, transparent 36%, rgba(2,6,14,.35) 100%);
}
.block-container { max-width: 1560px; padding: 2rem 2rem 3rem; }
[data-testid="stHeader"] { background: rgba(4,10,20,.45); backdrop-filter: blur(22px); }
[data-testid="stToolbar"] { right: 1rem; }
/* Hide the Streamlit navigation/sidebar rail: this page is a focused single-screen tool. */
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] { display: none !important; }
section.main > div { padding-left: 0 !important; }
h1, h2, h3, h4 { color: var(--text); font-weight: 600; letter-spacing: -.025em; line-height: 1.2; }
h1 { font-size: 2rem; } h2 { font-size: 1.5rem; } h3 { font-size: 1.2rem; }
p, label, .stMarkdown, .stCaption { color: var(--text); line-height: 1.5; }
small, [data-testid="stCaptionContainer"] { color: var(--text-soft); font-size: .875rem; }
code { color: #72e9ff; background: rgba(22,139,213,.12); border: 1px solid rgba(60,193,255,.13); border-radius: 6px; padding: 3px 6px; overflow-wrap: anywhere; }
.hero {
  position: relative; overflow: hidden; padding: 1.5rem 1.75rem; margin-bottom: 1.5rem;
  border: 1px solid rgba(165,212,255,.22); border-radius: var(--radius-xl);
  background: linear-gradient(115deg, rgba(13,45,77,.70), rgba(8,22,42,.58) 52%, rgba(44,31,82,.46));
  backdrop-filter: blur(30px) saturate(155%); -webkit-backdrop-filter: blur(30px) saturate(155%);
  box-shadow: var(--shadow-md), inset 0 1px 0 rgba(255,255,255,.10);
}
.hero:before { content:""; position:absolute; inset:0; pointer-events:none; background: linear-gradient(115deg, rgba(255,255,255,.08), transparent 35%, transparent 70%, rgba(70,166,255,.08)); }
.hero:after { content:""; position:absolute; left:0; right:0; bottom:0; height:1px; background:linear-gradient(90deg, transparent, rgba(47,217,255,.7), rgba(144,113,255,.45), transparent); }
.hero h1 { color:var(--text); margin:0; font-size:2rem; font-weight:600; }
.hero p { color:var(--text-soft); margin:.45rem 0 0; }
.metric-card {
  position:relative; overflow:hidden; min-height:126px; padding:1.25rem 1.35rem;
  border:1px solid rgba(162,208,255,.20); border-radius:var(--radius-lg);
  background:linear-gradient(145deg, rgba(20,54,86,.66), rgba(8,20,38,.62));
  backdrop-filter:blur(28px) saturate(165%); -webkit-backdrop-filter:blur(28px) saturate(165%);
  box-shadow:var(--shadow-sm), inset 0 1px 0 rgba(255,255,255,.08);
  transition:transform var(--ease), border-color var(--ease), box-shadow var(--ease);
}
.metric-card:after { content:""; position:absolute; width:170px; height:110px; right:-45px; top:-52px; border-radius:50%; background:var(--metric-glow,rgba(50,217,255,.24)); filter:blur(36px); pointer-events:none; }
.metric-card:before { content:""; position:absolute; left:0; top:18px; bottom:18px; width:3px; border-radius:0 4px 4px 0; background:var(--metric-color,var(--cyan)); box-shadow:0 0 20px var(--metric-glow,rgba(50,217,255,.4)); }
.metric-card:hover { transform:translateY(-2px); border-color:var(--line-bright); box-shadow:var(--shadow-md), inset 0 1px 0 rgba(255,255,255,.1); }
.metric-card .label { color:var(--text-soft); font-size:.875rem; font-weight:500; }
.metric-card .number { position:relative; z-index:1; color:var(--metric-color,var(--text)); font-size:2rem; font-weight:600; line-height:1.25; text-shadow:0 0 24px var(--metric-glow,transparent); }
.metric-card .hint { color:var(--text-muted); font-size:.75rem; }
.card-blue { --metric-color:#54c9ff; --metric-glow:rgba(48,155,255,.35); }
.card-green { --metric-color:#36e6bd; --metric-glow:rgba(33,225,176,.3); }
.card-amber { --metric-color:#ffc66e; --metric-glow:rgba(255,178,75,.3); }
.card-violet { --metric-color:#b19aff; --metric-glow:rgba(145,102,255,.32); }
[data-testid="stVerticalBlockBorderWrapper"] {
  border:1px solid rgba(158,205,255,.20) !important; border-radius:var(--radius-lg) !important;
  background:linear-gradient(140deg, rgba(12,29,51,.72), rgba(7,17,33,.60)) !important;
  backdrop-filter:blur(28px) saturate(150%); -webkit-backdrop-filter:blur(28px) saturate(150%);
  box-shadow:var(--shadow-sm), inset 0 1px 0 rgba(255,255,255,.055);
}
[data-testid="stExpander"] { border:1px solid rgba(153,202,255,.22); border-radius:var(--radius-md); background:rgba(9,23,43,.52); overflow:hidden; }
[data-testid="stExpander"] summary { color:var(--text); font-weight:500; }
[data-testid="stExpander"] summary:hover { color:var(--cyan); background:rgba(48,190,255,.06); }
[data-testid="stExpanderDetails"] { padding:1rem; }
.media-card { border:1px solid var(--line); border-radius:var(--radius-lg); padding:1rem; margin:.75rem 0 1rem; background:var(--glass); backdrop-filter:blur(24px); }
.small-muted { color:var(--text-soft); font-size:.875rem; }
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] button {
  min-height:40px; padding:.5rem 1rem; border-radius:var(--radius-md);
  border:1px solid rgba(157,204,255,.27); background:rgba(21,43,70,.72); color:var(--text);
  font-size:.875rem; font-weight:500; cursor:pointer;
  transition:background var(--ease), border-color var(--ease), color var(--ease), transform var(--ease), box-shadow var(--ease);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.055); backdrop-filter:blur(18px);
}
.stButton > button:hover, .stDownloadButton > button:hover, [data-testid="stFormSubmitButton"] button:hover { background:rgba(31,73,110,.82); border-color:rgba(50,217,255,.64); color:#fff; box-shadow:0 0 24px rgba(50,183,255,.12), inset 0 1px 0 rgba(255,255,255,.08); }
.stButton > button:active, .stDownloadButton > button:active { transform:translateY(1px); }
.stButton > button:focus-visible, .stDownloadButton > button:focus-visible, [data-testid="stFormSubmitButton"] button:focus-visible { outline:2px solid var(--cyan); outline-offset:3px; }
.stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primary"] { background:linear-gradient(115deg,#168fe9,#2fd8ff); color:#04101d; border-color:rgba(124,231,255,.85); font-weight:600; box-shadow:0 0 26px rgba(38,184,255,.2),inset 0 1px 0 rgba(255,255,255,.42); }
.stButton > button[kind="primary"]:hover, [data-testid="stFormSubmitButton"] button[kind="primary"]:hover { background:linear-gradient(115deg,#42b5ff,#7be9ff); }
button:disabled { opacity:.48; cursor:not-allowed; }
.stTextInput input, .stTextArea textarea, .stNumberInput input, .stSelectbox div[data-baseweb="select"] > div, .stMultiSelect div[data-baseweb="select"] > div {
  min-height:42px; border-radius:var(--radius-md); border:1px solid rgba(153,200,255,.22); background:rgba(4,13,27,.70); color:var(--text); font-size:.875rem;
}
.stTextInput input::placeholder, .stTextArea textarea::placeholder { color:var(--text-muted); }
.stTextInput input:focus, .stTextArea textarea:focus, .stNumberInput input:focus { border-color:var(--cyan); box-shadow:0 0 0 2px rgba(50,217,255,.13),0 0 20px rgba(50,217,255,.08); }
[data-baseweb="popover"] > div, [data-baseweb="menu"] { background:rgba(8,20,38,.96); border:1px solid var(--line); border-radius:var(--radius-md); box-shadow:var(--shadow-md); backdrop-filter:blur(24px); }
[data-baseweb="menu"] li:hover { background:rgba(37,89,132,.48); }
.stCheckbox label { color:var(--text); }
.stCheckbox [data-testid="stCheckbox"] { min-height:40px; }
.stCheckbox input:checked + div { background-color:var(--cyan); border-color:var(--cyan); }
[data-testid="stAlert"] { border-radius:var(--radius-md); border:1px solid var(--line); background:rgba(11,28,49,.88); color:var(--text); backdrop-filter:blur(20px); }
[data-testid="stNotification"] { border-radius:var(--radius-md); box-shadow:var(--shadow-md); backdrop-filter:blur(20px); }
hr { border-color:rgba(159,205,255,.16); }
[data-testid="stProgressBar"] > div { background:rgba(23,47,75,.8); }
[data-testid="stProgressBar"] > div > div { background:linear-gradient(90deg,var(--cyan),var(--blue),var(--violet)); }
* { scrollbar-color:rgba(101,158,214,.45) rgba(5,12,24,.4); }
*:focus-visible { outline-color:var(--cyan); }
@media (max-width: 768px) {
  .block-container { padding:1rem .75rem 2rem; }
  .hero { padding:1rem; }
  .hero h1 { font-size:1.5rem; }
  .metric-card { padding:.875rem; min-height:100px; }
  .metric-card .number { font-size:1.5rem; }
}
@media (prefers-reduced-motion: reduce) { *, *::before, *::after { transition-duration:.01ms !important; animation-duration:.01ms !important; scroll-behavior:auto !important; } }
/* Final visual pass: stronger liquid-glass depth while preserving the existing component tree. */
.stApp {
  background:
    radial-gradient(ellipse at 74% 8%, rgba(0, 173, 255, .30) 0%, transparent 28%),
    radial-gradient(ellipse at 92% 25%, rgba(25, 91, 220, .22) 0%, transparent 31%),
    radial-gradient(ellipse at 58% 65%, rgba(84, 44, 185, .19) 0%, transparent 34%),
    radial-gradient(ellipse at 8% 76%, rgba(0, 116, 210, .20) 0%, transparent 32%),
    radial-gradient(ellipse at 50% 120%, rgba(15, 40, 95, .50), transparent 48%),
    linear-gradient(135deg, #040914 0%, #07162b 46%, #090b1d 100%);
  background-attachment: fixed;
}
.stApp::before {
  content: "";
  position: fixed;
  inset: 0;
  z-index: -2;
  pointer-events: none;
  opacity: 1;
  background-image: linear-gradient(180deg, rgba(3, 8, 18, .40), rgba(3, 8, 18, .58)), url("__DAILY_BRIEFING_BACKGROUND__");
  background-size: cover;
  background-position: center 42%;
  background-repeat: no-repeat;
}
.stApp::after {
  background:
    linear-gradient(90deg, rgba(2,7,16,.20), transparent 45%, rgba(2,7,16,.10)),
    radial-gradient(ellipse at center, transparent 30%, rgba(2,5,13,.38) 100%);
}
.hero {
  background: linear-gradient(115deg, rgba(25,58,88,.66), rgba(8,22,43,.62) 48%, rgba(43,33,75,.54));
  border-color: rgba(159,211,255,.25);
  backdrop-filter: blur(34px) saturate(175%);
  -webkit-backdrop-filter: blur(34px) saturate(175%);
  box-shadow: 0 18px 48px rgba(0,0,0,.20), inset 0 1px 0 rgba(255,255,255,.13), inset 0 0 38px rgba(83,163,255,.055);
}
.metric-card {
  min-height: 118px;
  background: linear-gradient(145deg, rgba(29,65,99,.70), rgba(8,21,41,.66));
  border-color: rgba(162,211,255,.24);
  backdrop-filter: blur(34px) saturate(180%);
  -webkit-backdrop-filter: blur(34px) saturate(180%);
  box-shadow: 0 12px 32px rgba(0,0,0,.18), inset 0 1px 0 rgba(255,255,255,.12), inset 0 0 30px rgba(86,160,255,.045);
}
.metric-card:after { filter: blur(42px); opacity: .9; }
[data-testid="stVerticalBlockBorderWrapper"] {
  background: linear-gradient(135deg, rgba(18,40,66,.72), rgba(7,17,34,.68) 55%, rgba(22,19,48,.62)) !important;
  border-color: rgba(159,205,255,.22) !important;
  backdrop-filter: blur(32px) saturate(170%);
  -webkit-backdrop-filter: blur(32px) saturate(170%);
  box-shadow: 0 16px 38px rgba(0,0,0,.24), inset 0 1px 0 rgba(255,255,255,.12), inset 0 0 32px rgba(72,155,255,.055);
}
[data-testid="stExpander"] {
  background: linear-gradient(135deg, rgba(22,47,76,.72), rgba(7,18,36,.68)) !important;
  border-color: rgba(143,199,255,.24);
  backdrop-filter: blur(28px) saturate(175%);
  -webkit-backdrop-filter: blur(28px) saturate(175%);
  box-shadow: inset 0 1px 0 rgba(255,255,255,.07);
}
[data-testid="stExpander"] summary { min-height: 42px; }
[data-testid="stExpander"] summary:hover { background: rgba(39,174,255,.10); }
/* Glass filter tray: targets the existing filter row without changing Streamlit components. */
div[data-testid="stHorizontalBlock"]:has(.stSelectbox):has(.stTextInput) {
  padding: 1rem 1rem .65rem;
  margin: .4rem 0 .8rem;
  border: 1px solid rgba(155,207,255,.20);
  border-radius: 14px;
  background: linear-gradient(120deg, rgba(20,48,78,.70), rgba(8,20,39,.64), rgba(33,27,67,.56));
  backdrop-filter: blur(30px) saturate(170%);
  -webkit-backdrop-filter: blur(30px) saturate(170%);
  box-shadow: 0 12px 30px rgba(0,0,0,.13), inset 0 1px 0 rgba(255,255,255,.075);
}
.stTextInput input, .stTextArea textarea, .stNumberInput input,
.stSelectbox div[data-baseweb="select"] > div,
.stMultiSelect div[data-baseweb="select"] > div {
  background: rgba(4,13,29,.48);
  border-color: rgba(154,204,255,.24);
  box-shadow: inset 0 1px 0 rgba(255,255,255,.035);
}
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] button {
  background: linear-gradient(135deg, rgba(27,54,84,.68), rgba(13,28,50,.64));
  border-color: rgba(151,204,255,.26);
  backdrop-filter: blur(22px) saturate(150%);
  -webkit-backdrop-filter: blur(22px) saturate(150%);
}
.stButton > button:hover, .stDownloadButton > button:hover, [data-testid="stFormSubmitButton"] button:hover {
  background: linear-gradient(135deg, rgba(24,101,151,.68), rgba(35,56,105,.64));
  border-color: rgba(57,213,255,.62);
}
code { background: rgba(0,154,220,.11); border-color: rgba(70,202,255,.17); }
@media (max-width: 768px) {
  div[data-testid="stHorizontalBlock"]:has(.stSelectbox):has(.stTextInput) { padding: .75rem; }
}

/* Streamlit host chrome: hide the cloud deployment action for this internal tool. */
[data-testid="stAppDeployButton"], button[title="Deploy"], [data-testid="stHeaderActionElements"] button[title="Deploy"] {
  display: none !important;
}
[data-testid="stHeader"] { background: rgba(3, 8, 18, .18) !important; }

/* Real astrophotography background: NASA/JPL-Caltech, Whirlpool Galaxy (M51). */
.stApp {
  background: #030814 !important;
  background-attachment: fixed !important;
}
.stApp::before {
  content: "";
  position: fixed;
  inset: 0;
  z-index: -2;
  pointer-events: none;
  opacity: 1;
  background-image:
    linear-gradient(110deg, rgba(2, 8, 20, .76) 0%, rgba(3, 11, 27, .52) 48%, rgba(5, 8, 24, .68) 100%),
    url("__DAILY_BRIEFING_BACKGROUND__");
  background-size: cover;
  background-position: center center;
  background-repeat: no-repeat;
}
.stApp::after {
  content: "";
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background:
    radial-gradient(ellipse at 72% 14%, rgba(0, 174, 255, .14), transparent 38%),
    linear-gradient(180deg, rgba(3, 8, 18, .10), rgba(3, 8, 18, .32));
}

/* Softer, more transparent liquid-glass surfaces; retain legible contrast. */
.hero {
  background: linear-gradient(125deg, rgba(14, 34, 58, .43), rgba(7, 18, 38, .30) 54%, rgba(31, 24, 61, .27)) !important;
  backdrop-filter: blur(30px) saturate(165%);
  -webkit-backdrop-filter: blur(30px) saturate(165%);
  border-color: rgba(173, 220, 255, .23);
  box-shadow: 0 18px 48px rgba(0,0,0,.17), inset 0 1px 0 rgba(255,255,255,.12), inset 0 0 28px rgba(87,175,255,.04);
}
.metric-card {
  background: linear-gradient(145deg, rgba(17, 48, 78, .43), rgba(5, 17, 36, .32)) !important;
  backdrop-filter: blur(30px) saturate(175%);
  -webkit-backdrop-filter: blur(30px) saturate(175%);
  border-color: rgba(164, 213, 255, .24);
  box-shadow: 0 12px 30px rgba(0,0,0,.14), inset 0 1px 0 rgba(255,255,255,.11), inset 0 0 24px rgba(86,160,255,.04);
}
[data-testid="stVerticalBlockBorderWrapper"] {
  background: linear-gradient(135deg, rgba(10, 27, 48, .39), rgba(5, 13, 29, .27) 58%, rgba(21, 19, 48, .26)) !important;
  backdrop-filter: blur(30px) saturate(165%);
  -webkit-backdrop-filter: blur(30px) saturate(165%);
  border-color: rgba(164, 210, 255, .22) !important;
  box-shadow: 0 12px 30px rgba(0,0,0,.13), inset 0 1px 0 rgba(255,255,255,.075);
}
[data-testid="stExpander"] {
  background: linear-gradient(135deg, rgba(14, 32, 55, .36), rgba(5, 14, 31, .27)) !important;
  backdrop-filter: blur(26px) saturate(165%);
  -webkit-backdrop-filter: blur(26px) saturate(165%);
  border-color: rgba(161, 211, 255, .23);
}
div[data-testid="stHorizontalBlock"]:has(.stSelectbox):has(.stTextInput) {
  background: linear-gradient(120deg, rgba(13, 35, 60, .36), rgba(5, 15, 32, .28), rgba(29, 22, 57, .24));
  backdrop-filter: blur(28px) saturate(165%);
  -webkit-backdrop-filter: blur(28px) saturate(165%);
}
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] button {
  background: linear-gradient(135deg, rgba(17, 40, 65, .58), rgba(8, 22, 42, .48));
  backdrop-filter: blur(18px) saturate(145%);
  -webkit-backdrop-filter: blur(18px) saturate(145%);
}
@media (max-width: 768px) {
  .stApp::before { background-position: 58% center; }
}

/* Liquid-glass refinement: richer frosted surfaces, softer highlights, rounded cells. */
:root {
  --status-pending: #ffc27a;
  --status-pending-bg: rgba(255, 166, 77, .15);
  --status-pending-line: rgba(255, 190, 115, .42);
  --status-valid: #75e6ff;
  --status-valid-bg: rgba(49, 195, 235, .15);
  --status-valid-line: rgba(100, 220, 255, .42);
}
/* Each Streamlit bordered row becomes a substantial frosted-glass tile. */
[data-testid="stVerticalBlockBorderWrapper"] {
  position: relative;
  overflow: hidden;
  border: 1px solid rgba(177, 215, 255, .25) !important;
  border-radius: 18px !important;
  background:
    linear-gradient(135deg, rgba(22, 39, 62, .78) 0%, rgba(12, 25, 45, .72) 48%, rgba(24, 27, 52, .68) 100%) !important;
  backdrop-filter: blur(28px) saturate(145%) contrast(103%);
  -webkit-backdrop-filter: blur(28px) saturate(145%) contrast(103%);
  box-shadow:
    0 12px 30px rgba(0, 0, 0, .22),
    inset 0 1px 0 rgba(255, 255, 255, .13),
    inset 0 -1px 0 rgba(130, 190, 255, .06),
    inset 0 0 26px rgba(100, 163, 255, .055);
}
[data-testid="stVerticalBlockBorderWrapper"]::before {
  content: "";
  position: absolute;
  inset: 0;
  border-radius: inherit;
  pointer-events: none;
  background: linear-gradient(118deg, rgba(255,255,255,.055), transparent 28%, transparent 72%, rgba(102,180,255,.045));
}
[data-testid="stExpander"] {
  border: 1px solid rgba(169, 211, 255, .30) !important;
  border-radius: 14px !important;
  background: linear-gradient(135deg, rgba(31, 48, 73, .78), rgba(18, 30, 52, .74)) !important;
  backdrop-filter: blur(24px) saturate(150%);
  -webkit-backdrop-filter: blur(24px) saturate(150%);
  box-shadow: inset 0 1px 0 rgba(255,255,255,.14), 0 5px 18px rgba(0,0,0,.14);
}
[data-testid="stExpander"] summary {
  border-radius: 12px;
  background: linear-gradient(110deg, rgba(63, 91, 126, .22), rgba(29, 46, 76, .18));
}
[data-testid="stExpander"] summary:hover {
  background: linear-gradient(110deg, rgba(58, 174, 225, .20), rgba(98, 113, 211, .16));
}
.hero, .metric-card {
  background-color: rgba(14, 30, 52, .68) !important;
}
.metric-card {
  border-radius: 18px;
  box-shadow: 0 14px 34px rgba(0,0,0,.22), inset 0 1px 0 rgba(255,255,255,.14), inset 0 0 28px rgba(94,160,255,.07);
}
/* Status pills: warm amber for review, cool cyan-blue for verified. */
.status-pill {
  display: inline-flex;
  align-items: center;
  gap: .42rem;
  padding: .32rem .68rem;
  border-radius: 999px;
  font-size: .84rem;
  font-weight: 650;
  letter-spacing: .005em;
  white-space: nowrap;
  border: 1px solid;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.09), 0 3px 12px rgba(0,0,0,.10);
}
.status-pill.pending {
  color: var(--status-pending);
  background: var(--status-pending-bg);
  border-color: var(--status-pending-line);
}
.status-pill.valid {
  color: var(--status-valid);
  background: var(--status-valid-bg);
  border-color: var(--status-valid-line);
}
.status-dot { font-size: .76rem; line-height: 1; }
.stTextInput input, .stTextArea textarea, .stNumberInput input,
.stSelectbox div[data-baseweb="select"] > div,
.stMultiSelect div[data-baseweb="select"] > div {
  background: rgba(10, 22, 40, .78) !important;
  border-color: rgba(168, 208, 255, .28) !important;
  border-radius: 12px !important;
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
}
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] button {
  border-radius: 12px;
  background: linear-gradient(135deg, rgba(35, 59, 88, .82), rgba(17, 33, 57, .78));
  border-color: rgba(170, 210, 255, .30);
  box-shadow: inset 0 1px 0 rgba(255,255,255,.12), 0 5px 16px rgba(0,0,0,.14);
}
@media (max-width: 768px) {
  [data-testid="stVerticalBlockBorderWrapper"] { border-radius: 15px !important; }
  .status-pill { font-size: .78rem; padding: .28rem .55rem; }
}


/* Final Liquid Glass polish + subdued Streamlit chrome */
[data-testid="stHeader"] {
  height: 0 !important;
  min-height: 0 !important;
  background: transparent !important;
  box-shadow: none !important;
}
[data-testid="stToolbar"], [data-testid="stAppDeployButton"],
[data-testid="stHeaderActionElements"], button[title="Deploy"] {
  display: none !important;
  visibility: hidden !important;
}
.block-container { padding-top: 1.25rem !important; }
.stApp::before {
  background-image:
    linear-gradient(180deg, rgba(3, 8, 18, .56) 0%, rgba(3, 8, 18, .40) 42%, rgba(2, 7, 16, .70) 100%),
    url("__DAILY_BRIEFING_BACKGROUND__") !important;
  background-size: cover !important;
  background-position: center 28% !important;
  background-repeat: no-repeat !important;
  opacity: 1 !important;
}
.stApp::after {
  background: radial-gradient(ellipse at 50% 18%, rgba(71, 139, 193, .08), transparent 56%),
              linear-gradient(180deg, rgba(2, 7, 16, .04), rgba(2, 7, 16, .24)) !important;
}
/* Frosted, rounded media rows: enough opacity for readability, visible background blur. */
[data-testid="stVerticalBlockBorderWrapper"] {
  position: relative !important;
  overflow: hidden !important;
  border: 1px solid rgba(188, 218, 255, .22) !important;
  border-radius: 18px !important;
  background: linear-gradient(135deg, rgba(25, 40, 59, .80), rgba(12, 25, 43, .75) 55%, rgba(25, 27, 47, .72)) !important;
  backdrop-filter: blur(30px) saturate(145%) !important;
  -webkit-backdrop-filter: blur(30px) saturate(145%) !important;
  box-shadow: 0 12px 30px rgba(0,0,0,.22), inset 0 1px 0 rgba(255,255,255,.12), inset 0 0 24px rgba(111,170,230,.055) !important;
}
[data-testid="stVerticalBlockBorderWrapper"]::before {
  content: ""; position: absolute; inset: 0; border-radius: inherit; pointer-events: none;
  background: linear-gradient(118deg, rgba(255,255,255,.07), transparent 30%, transparent 72%, rgba(116,184,255,.06));
}
[data-testid="stExpander"] {
  border: 1px solid rgba(174, 209, 246, .30) !important;
  border-radius: 14px !important;
  overflow: hidden !important;
  background: linear-gradient(135deg, rgba(38, 56, 78, .83), rgba(20, 34, 54, .79)) !important;
  backdrop-filter: blur(26px) saturate(155%) !important;
  -webkit-backdrop-filter: blur(26px) saturate(155%) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.14), 0 6px 18px rgba(0,0,0,.14) !important;
}
[data-testid="stExpander"] summary {
  background: linear-gradient(110deg, rgba(99, 133, 171, .22), rgba(48, 72, 104, .18)) !important;
  border-radius: 12px !important;
}
[data-testid="stExpander"] summary:hover {
  background: linear-gradient(110deg, rgba(69, 175, 218, .22), rgba(113, 123, 211, .18)) !important;
}
.hero, .metric-card {
  backdrop-filter: blur(32px) saturate(160%) !important;
  -webkit-backdrop-filter: blur(32px) saturate(160%) !important;
  border: 1px solid rgba(184, 220, 255, .24) !important;
  box-shadow: 0 16px 38px rgba(0,0,0,.20), inset 0 1px 0 rgba(255,255,255,.14) !important;
}
.stTextInput input, .stTextArea textarea, .stNumberInput input,
.stSelectbox div[data-baseweb="select"] > div,
.stMultiSelect div[data-baseweb="select"] > div {
  background: rgba(17, 29, 46, .88) !important;
  border: 1px solid rgba(173, 207, 245, .30) !important;
  border-radius: 12px !important;
  backdrop-filter: blur(20px) !important;
  -webkit-backdrop-filter: blur(20px) !important;
}
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] button {
  border-radius: 13px !important;
  border: 1px solid rgba(177, 211, 249, .32) !important;
  background: linear-gradient(135deg, rgba(42, 65, 91, .88), rgba(20, 37, 59, .84)) !important;
  backdrop-filter: blur(20px) saturate(145%) !important;
  -webkit-backdrop-filter: blur(20px) saturate(145%) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.13), 0 5px 16px rgba(0,0,0,.16) !important;
}
.stButton > button:hover, .stDownloadButton > button:hover, [data-testid="stFormSubmitButton"] button:hover {
  border-color: rgba(94, 213, 255, .58) !important;
  background: linear-gradient(135deg, rgba(46, 91, 123, .92), rgba(35, 47, 83, .88)) !important;
}



/* ===== Daily Briefing: cohesive liquid-glass finish ===== */
:root {
  --db-ink: #07111f;
  --db-glass: rgba(8, 20, 38, .76);
  --db-glass-raised: rgba(13, 31, 54, .84);
  --db-stroke: rgba(174, 216, 255, .25);
  --db-cyan: #48d9ff;
  --db-cyan-soft: #9cecff;
  --db-muted: #a9bfd7;
  --db-amber: #ffc477;
  --db-green: #54e6c2;
}
html, body, [data-testid="stAppViewContainer"] { background: #050b15 !important; }
.stApp {
  background: #050b15 !important;
  color: #edf6ff !important;
}
/* Use the user's Milky Way photo itself, bundled in this file, with a dark readability veil. */
.stApp::before {
  content: "" !important;
  position: fixed !important;
  inset: 0 !important;
  z-index: -2 !important;
  pointer-events: none !important;
  opacity: 1 !important;
  background-image:
    linear-gradient(180deg, rgba(2, 8, 18, .48) 0%, rgba(3, 10, 22, .55) 54%, rgba(2, 7, 16, .78) 100%),
    linear-gradient(90deg, rgba(3, 9, 19, .28), rgba(3, 9, 19, .06) 52%, rgba(3, 9, 19, .26)),
    url("__DAILY_BRIEFING_BACKGROUND__");
  background-size: cover !important;
  background-position: center 23% !important;
  background-repeat: no-repeat !important;
  transform: translateZ(0);
}
.stApp::after {
  content: "" !important;
  position: fixed !important;
  inset: 0 !important;
  z-index: -1 !important;
  pointer-events: none !important;
  background:
    radial-gradient(ellipse at 50% 0%, rgba(42, 156, 255, .13), transparent 43%),
    radial-gradient(ellipse at 82% 46%, rgba(37, 197, 229, .07), transparent 34%),
    linear-gradient(180deg, rgba(2, 8, 18, .06), rgba(2, 7, 16, .23));
}
.block-container { max-width: 1480px !important; padding: 1.35rem 1.5rem 3rem !important; }
/* Hide Streamlit chrome that competes with the product header. */
[data-testid="stAppDeployButton"], button[title="Deploy"],
[data-testid="stHeaderActionElements"] button[title="Deploy"],
[data-testid="stToolbar"] { display: none !important; }
[data-testid="stHeader"] { height: 0 !important; min-height: 0 !important; background: transparent !important; }
[data-testid="stDecoration"] { display: none !important; }

h1, h2, h3, h4 { color: #f2f8ff !important; letter-spacing: -.035em !important; }
h1 { font-size: clamp(1.8rem, 2.5vw, 2.35rem) !important; font-weight: 650 !important; }
h2 { font-size: 1.45rem !important; font-weight: 620 !important; }
h3 { font-size: 1.12rem !important; font-weight: 600 !important; }
p, label, [data-testid="stMarkdownContainer"] { color: #e1ecfa; }
[data-testid="stCaptionContainer"], .stCaption { color: #a9bfd7 !important; }

.hero {
  padding: 1.45rem 1.65rem !important;
  margin: 0 0 1.25rem !important;
  border-radius: 22px !important;
  border: 1px solid rgba(176, 220, 255, .28) !important;
  background: linear-gradient(120deg, rgba(8, 25, 47, .86), rgba(8, 23, 42, .68) 52%, rgba(18, 25, 49, .70)) !important;
  backdrop-filter: blur(32px) saturate(150%) !important;
  -webkit-backdrop-filter: blur(32px) saturate(150%) !important;
  box-shadow: 0 18px 48px rgba(0,0,0,.24), inset 0 1px 0 rgba(255,255,255,.13) !important;
}
.metric-card {
  min-height: 112px !important;
  padding: 1.05rem 1.2rem !important;
  border-radius: 18px !important;
  border: 1px solid rgba(177, 218, 255, .26) !important;
  background: linear-gradient(145deg, rgba(15, 42, 69, .86), rgba(7, 19, 36, .82) 72%, rgba(14, 25, 46, .80)) !important;
  backdrop-filter: blur(30px) saturate(160%) !important;
  -webkit-backdrop-filter: blur(30px) saturate(160%) !important;
  box-shadow: 0 12px 32px rgba(0,0,0,.22), inset 0 1px 0 rgba(255,255,255,.12) !important;
}
.metric-card .label { color: #c2d5e9 !important; font-size: .82rem !important; }
.metric-card .number { color: #f1f8ff !important; font-size: 2rem !important; text-shadow: 0 0 22px rgba(65, 204, 255, .18) !important; }
.metric-card .hint { color: #a8c1db !important; }

/* Actual media rows: matte frosted glass with a quiet cyan rim. */
[data-testid="stVerticalBlockBorderWrapper"] {
  position: relative !important;
  overflow: hidden !important;
  border: 1px solid rgba(174, 211, 246, .25) !important;
  border-radius: 19px !important;
  background: linear-gradient(132deg, rgba(12, 29, 49, .88), rgba(8, 19, 34, .82) 54%, rgba(16, 24, 43, .84)) !important;
  backdrop-filter: blur(30px) saturate(145%) !important;
  -webkit-backdrop-filter: blur(30px) saturate(145%) !important;
  box-shadow: 0 12px 34px rgba(0,0,0,.24), inset 0 1px 0 rgba(255,255,255,.10) !important;
}
[data-testid="stVerticalBlockBorderWrapper"]::after {
  content: ""; position: absolute; inset: 0; border-radius: inherit; pointer-events: none;
  background: linear-gradient(112deg, rgba(255,255,255,.055), transparent 27%, transparent 76%, rgba(71,196,255,.045));
}
[data-testid="stExpander"] {
  border: 1px solid rgba(163, 207, 249, .28) !important;
  border-radius: 15px !important;
  overflow: hidden !important;
  background: linear-gradient(140deg, rgba(24, 46, 72, .90), rgba(11, 25, 44, .88)) !important;
  backdrop-filter: blur(26px) saturate(150%) !important;
  -webkit-backdrop-filter: blur(26px) saturate(150%) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.10), 0 8px 20px rgba(0,0,0,.15) !important;
}
[data-testid="stExpander"] summary { min-height: 42px !important; color: #eff7ff !important; font-weight: 600 !important; }
[data-testid="stExpander"] summary:hover { background: rgba(54, 170, 226, .10) !important; color: var(--db-cyan-soft) !important; }
[data-testid="stExpanderDetails"] { padding: 1rem 1.05rem 1.1rem !important; }

/* Status pills: warm amber for pending, mint-cyan for verified. */
.status-pill {
  display: inline-flex !important; align-items: center !important; gap: .4rem !important;
  padding: .30rem .68rem !important; border-radius: 999px !important;
  font-size: .78rem !important; font-weight: 650 !important; white-space: nowrap !important;
  backdrop-filter: blur(14px) !important; -webkit-backdrop-filter: blur(14px) !important;
}
.status-pill.pending {
  color: #ffd092 !important; background: rgba(160, 91, 24, .24) !important;
  border: 1px solid rgba(255, 183, 93, .45) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.07), 0 0 16px rgba(255,167,64,.06) !important;
}
.status-pill.valid {
  color: #8df5dc !important; background: rgba(14, 145, 126, .23) !important;
  border: 1px solid rgba(62, 231, 195, .42) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.08), 0 0 18px rgba(37,220,188,.07) !important;
}
.status-pill.pending .status-dot { color: #ffbd68 !important; }
.status-pill.valid .status-dot { color: #42e7bf !important; }

/* Inputs and actions share the same glass language. */
.stTextInput input, .stTextArea textarea, .stNumberInput input,
.stSelectbox div[data-baseweb="select"] > div,
.stMultiSelect div[data-baseweb="select"] > div {
  min-height: 42px !important; color: #edf6ff !important;
  background: rgba(5, 16, 31, .88) !important;
  border: 1px solid rgba(160, 203, 245, .27) !important;
  border-radius: 11px !important;
  backdrop-filter: blur(20px) !important; -webkit-backdrop-filter: blur(20px) !important;
}
.stTextInput input::placeholder, .stTextArea textarea::placeholder { color: #91a9c3 !important; }
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] button {
  min-height: 40px !important; border-radius: 12px !important;
  color: #eaf6ff !important; border: 1px solid rgba(163, 207, 250, .30) !important;
  background: linear-gradient(135deg, rgba(31, 58, 86, .91), rgba(13, 31, 52, .90)) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.10), 0 6px 18px rgba(0,0,0,.16) !important;
  backdrop-filter: blur(18px) saturate(145%) !important;
  -webkit-backdrop-filter: blur(18px) saturate(145%) !important;
  transition: border-color .18s ease, box-shadow .18s ease, transform .18s ease !important;
}
.stButton > button:hover, .stDownloadButton > button:hover, [data-testid="stFormSubmitButton"] button:hover {
  border-color: rgba(73, 218, 255, .62) !important;
  box-shadow: 0 0 22px rgba(44, 193, 255, .12), inset 0 1px 0 rgba(255,255,255,.13) !important;
  transform: translateY(-1px) !important;
}
.stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primary"] {
  color: #03121e !important; border-color: rgba(110, 233, 255, .78) !important;
  background: linear-gradient(120deg, #43caff, #63f0df) !important;
}
[data-baseweb="popover"] > div, [data-baseweb="menu"] {
  background: rgba(7, 20, 37, .98) !important; border: 1px solid var(--db-stroke) !important;
  border-radius: 12px !important; backdrop-filter: blur(24px) !important;
}
[data-testid="stAlert"] { border-radius: 14px !important; background: rgba(9, 25, 43, .93) !important; border: 1px solid var(--db-stroke) !important; }
hr { border-color: rgba(170, 210, 248, .17) !important; }
@media (max-width: 768px) {
  .block-container { padding: .85rem .7rem 2rem !important; }
  .metric-card { min-height: 96px !important; padding: .8rem !important; }
  .metric-card .number { font-size: 1.55rem !important; }
}



/* Liquid Glass refinement — final overrides, presentation only. */
:root {
  --glass-stroke: rgba(175, 221, 255, .28);
  --glass-shine: rgba(225, 246, 255, .12);
  --glass-shadow: 0 16px 42px rgba(0, 4, 14, .30);
}
/* The user's Milky Way coastline photo is embedded locally; no external image dependency. */
.stApp::before {
  background-image:
    linear-gradient(180deg, rgba(2, 8, 18, .38) 0%, rgba(3, 10, 22, .49) 52%, rgba(2, 7, 16, .70) 100%),
    linear-gradient(90deg, rgba(3, 9, 19, .32), rgba(3, 9, 19, .08) 54%, rgba(3, 9, 19, .30)),
    url("__DAILY_BRIEFING_BACKGROUND__") !important;
  background-size: cover !important;
  background-position: center 36% !important;
  background-repeat: no-repeat !important;
}
.stApp::after {
  background:
    radial-gradient(ellipse at 18% 16%, rgba(42, 202, 255, .09), transparent 32%),
    radial-gradient(ellipse at 82% 38%, rgba(137, 103, 255, .10), transparent 36%),
    linear-gradient(180deg, rgba(2, 7, 17, .02), rgba(2, 7, 17, .22)) !important;
}
/* Remove Streamlit's account/avatar controls: this is a local single-user dashboard. */
[data-testid="stAppHeader"],
[data-testid="stHeaderActionElements"],
[data-testid="stToolbar"],
[data-testid="stAppDeployButton"],
[data-testid="stDecoration"],
header[data-testid="stHeader"] {
  display: none !important;
  height: 0 !important;
  min-height: 0 !important;
  visibility: hidden !important;
}
.block-container { padding-top: 1.1rem !important; }
/* Glass surfaces: a translucent tinted pane, a soft top reflection and a cool rim. */
[data-testid="stVerticalBlockBorderWrapper"],
[data-testid="stExpander"],
[data-testid="stForm"],
[data-testid="stPopover"],
.hero {
  position: relative !important;
  border: 1px solid var(--glass-stroke) !important;
  border-radius: 18px !important;
  background: linear-gradient(135deg,
    rgba(20, 48, 77, .76) 0%,
    rgba(8, 22, 43, .72) 46%,
    rgba(26, 27, 55, .70) 100%) !important;
  -webkit-backdrop-filter: blur(26px) saturate(155%) !important;
  backdrop-filter: blur(26px) saturate(155%) !important;
  box-shadow: var(--glass-shadow), inset 0 1px 0 var(--glass-shine), inset 0 0 24px rgba(92, 171, 255, .035) !important;
}
[data-testid="stVerticalBlockBorderWrapper"]::before,
[data-testid="stExpander"]::before,
.hero::before {
  content: "" !important;
  position: absolute !important;
  inset: 0 !important;
  border-radius: inherit !important;
  pointer-events: none !important;
  background: linear-gradient(120deg, rgba(255,255,255,.075), transparent 28%, transparent 72%, rgba(76,196,255,.055)) !important;
}
[data-testid="stExpander"] { overflow: hidden !important; }
[data-testid="stExpander"] summary {
  background: linear-gradient(115deg, rgba(36, 67, 101, .62), rgba(14, 29, 52, .62)) !important;
  border: 1px solid rgba(172, 218, 255, .19) !important;
  border-radius: 12px !important;
  backdrop-filter: blur(22px) saturate(145%) !important;
}
[data-testid="stExpander"] summary:hover {
  border-color: rgba(60, 213, 255, .55) !important;
  box-shadow: 0 0 20px rgba(35, 179, 255, .10), inset 0 1px 0 rgba(255,255,255,.10) !important;
}
.metric-card {
  border-radius: 18px !important;
  background: linear-gradient(140deg, rgba(25, 63, 98, .78), rgba(8, 24, 45, .76) 58%, rgba(24, 31, 61, .74)) !important;
  border-color: rgba(169, 218, 255, .31) !important;
  backdrop-filter: blur(28px) saturate(165%) !important;
  -webkit-backdrop-filter: blur(28px) saturate(165%) !important;
  box-shadow: 0 14px 36px rgba(0,0,0,.24), inset 0 1px 0 rgba(255,255,255,.15), inset 0 0 28px rgba(95,177,255,.045) !important;
}
/* Inputs and dropdowns remain dark even when their option menu is open. */
.stTextInput input, .stTextArea textarea, .stNumberInput input,
.stSelectbox [data-baseweb="select"] > div,
.stMultiSelect [data-baseweb="select"] > div {
  color: #edf6ff !important;
  background: linear-gradient(135deg, rgba(10, 27, 49, .90), rgba(12, 25, 46, .84)) !important;
  border: 1px solid rgba(151, 203, 250, .28) !important;
  border-radius: 11px !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.055) !important;
  -webkit-backdrop-filter: blur(18px) saturate(145%) !important;
  backdrop-filter: blur(18px) saturate(145%) !important;
}
[data-baseweb="popover"], [data-baseweb="popover"] > div,
[data-baseweb="menu"], [role="listbox"] {
  background: rgba(7, 17, 33, .98) !important;
  color: #edf6ff !important;
  border: 1px solid rgba(126, 196, 247, .32) !important;
  border-radius: 12px !important;
  box-shadow: 0 18px 44px rgba(0,0,0,.48), inset 0 1px 0 rgba(255,255,255,.08) !important;
  -webkit-backdrop-filter: blur(24px) saturate(145%) !important;
  backdrop-filter: blur(24px) saturate(145%) !important;
}
[data-baseweb="menu"] li, [role="option"] {
  color: #e5f1ff !important;
  background: transparent !important;
}
[data-baseweb="menu"] li:hover, [role="option"]:hover,
[aria-selected="true"][role="option"] {
  color: #fff !important;
  background: linear-gradient(90deg, rgba(18, 128, 193, .36), rgba(68, 96, 178, .25)) !important;
}
[data-baseweb="select"] svg { color: #9bdfff !important; }
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] button {
  border-radius: 12px !important;
  background: linear-gradient(135deg, rgba(31, 60, 91, .82), rgba(10, 27, 49, .84)) !important;
  border-color: rgba(153, 205, 255, .32) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.11), 0 7px 20px rgba(0,0,0,.15) !important;
  -webkit-backdrop-filter: blur(18px) !important;
  backdrop-filter: blur(18px) !important;
}
.stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primary"] {
  background: linear-gradient(115deg, rgba(0, 148, 220, .94), rgba(52, 207, 242, .92)) !important;
  color: #03121e !important;
}
/* Status chips: warm amber for pending, cool green for validated. */
.status-pill.pending {
  color: #ffd08a !important; background: rgba(196, 119, 30, .18) !important;
  border: 1px solid rgba(255, 185, 83, .45) !important; border-radius: 999px !important;
}
.status-pill.valid {
  color: #76f0d1 !important; background: rgba(16, 181, 139, .16) !important;
  border: 1px solid rgba(55, 233, 189, .40) !important; border-radius: 999px !important;
}
.status-pending, [data-testid="stMarkdownContainer"] .status-pending {
  color: #ffd08a !important; background: rgba(196, 119, 30, .18) !important;
  border: 1px solid rgba(255, 185, 83, .45) !important; border-radius: 999px !important;
}
.status-verified, [data-testid="stMarkdownContainer"] .status-verified {
  color: #76f0d1 !important; background: rgba(16, 181, 139, .16) !important;
  border: 1px solid rgba(55, 233, 189, .40) !important; border-radius: 999px !important;
}

</style>
<div class="hero"><h1>The Daily Briefing — Sources</h1><p>Gestion des médias, des flux RSS, des statuts et des sauvegardes locales.</p></div>
""".replace("__DAILY_BRIEFING_BACKGROUND__", _background_uri), unsafe_allow_html=True)

# State-backed actions are intentionally persisted immediately to SQLite.
media_rows = store.get_media()
all_links = [link for media in media_rows for link in media["links"]]
all_count = len(all_links)
valid_links = sum(link["status"] == "Validée" for link in all_links)
check_links = sum(link["status"] == "À vérifier" for link in all_links)
check_media = sum(media["status"] == "À vérifier" for media in media_rows)

head_left, head_right = st.columns([5, 1.5])
with head_left:
    st.subheader("Dashboard")
    dash_type = st.radio("Statistiques pour", ["Toutes", "France", "International"], horizontal=True, key="dash_type")
with head_right:
    st.write("")
    st.write("")
    db_bytes = store.get_database_bytes()
    st.download_button("Sauvegarder la base", data=db_bytes, file_name="daily_briefing_sources_backup.db", mime="application/x-sqlite3", use_container_width=True, help="Télécharge une copie complète de la base SQLite sur ton ordinateur.")

selected_media = [m for m in media_rows if dash_type == "Toutes" or m["type"] == dash_type]
selected_links = [l for m in selected_media for l in m["links"]]
metric_cols = st.columns(4)
metrics = [
    ("Médias", len(selected_media), f"{sum(m['status']=='À vérifier' for m in selected_media)} à vérifier", "card-blue"),
    ("Liens RSS", len(selected_links), f"{sum(l['status']=='À vérifier' for l in selected_links)} à vérifier", "card-violet"),
    ("Liens validés", sum(l["status"] == "Validée" for l in selected_links), "Statut individuel des URL", "card-green"),
    ("Liens à vérifier", sum(l["status"] == "À vérifier" for l in selected_links), "Statut individuel des URL", "card-amber"),
]
for col, (label, number, hint, color) in zip(metric_cols, metrics):
    with col:
        st.markdown(f'<div class="metric-card {color}"><div class="label">{label}</div><div class="number">{number}</div><div class="hint">{hint}</div></div>', unsafe_allow_html=True)

st.caption(f"Dashboard filtré sur : {dash_type}. {check_media} média(s) à vérifier au total ; les cartes respectent le filtre de type.")
st.divider()

def infer_media_from_url(raw_url: str) -> str:
    """Infer a readable media label from a URL, including Google News site: searches."""
    parsed = urlparse(raw_url.strip())
    host = (parsed.hostname or "").lower()
    known = {
        "www.francetvinfo.fr": "Franceinfo", "francetvinfo.fr": "Franceinfo",
        "www.lemonde.fr": "Le Monde", "lemonde.fr": "Le Monde",
        "www.lesechos.fr": "Les Échos", "lesechos.fr": "Les Échos",
        "www.reuters.com": "Reuters", "reuters.com": "Reuters",
        "www.bbc.co.uk": "BBC News", "feeds.bbci.co.uk": "BBC News", "bbc.com": "BBC News",
        "www.ft.com": "Financial Times", "ft.com": "Financial Times",
        "www.economist.com": "The Economist", "economist.com": "The Economist",
        "www.theguardian.com": "The Guardian", "theguardian.com": "The Guardian",
        "www.bfmtv.com": "BFM", "bfmtv.com": "BFM",
        "www.lefigaro.fr": "Le Figaro", "lefigaro.fr": "Le Figaro",
        "www.latribune.fr": "La Tribune", "latribune.fr": "La Tribune",
    }
    if host in {"news.google.com", "news.google.fr"}:
        query = parse_qs(parsed.query).get("q", [""])[0]
        decoded = unquote(query).lower()
        match = re.search(r"site:([^ +&]+)", decoded)
        if match:
            site = match.group(1).split("/")[0].removeprefix("www.")
            aliases = {"reuters.com":"Reuters", "francetvinfo.fr":"Franceinfo", "lesechos.fr":"Les Échos", "lemonde.fr":"Le Monde", "boursorama.com":"Boursorama", "latribune.fr":"La Tribune", "independent.co.uk":"The Independent", "economist.com":"The Economist", "contrepoints.org":"Contrepoints", "lalettreliberale.fr":"La Lettre Libérale", "lepoint.fr":"Le Point"}
            if site in aliases: return aliases[site]
            return site.split(".")[0].replace("-", " ").title()
    if host in known: return known[host]
    domain = host.removeprefix("www.").split(":")[0]
    label = domain.split(".")[0].replace("-", " ").title()
    return label or "Nouveau média"

with st.expander("Ajouter un lien RSS", expanded=False):
    with st.form("add_link_form", clear_on_submit=True):
        url = st.text_input("URL du flux", placeholder="Colle ici l'URL RSS/Atom…")
        source_type = st.selectbox("Édition", ["France", "International"], help="Choisis l'édition qui utilisera ce flux.")
        submitted = st.form_submit_button("Détecter le média et ajouter le lien", type="primary")
        if submitted:
            try:
                inferred_media = infer_media_from_url(url)
                parsed_url = urlparse(url.strip())
                path_topic = parsed_url.path.rstrip("/").split("/")[-1].replace("_", " ").replace("-", " ").strip()
                topic = path_topic.title() if path_topic and "." not in path_topic else "Flux RSS"
                store.add_link(inferred_media, source_type, url, topic)
                st.success(f"Lien ajouté à {inferred_media}. Statut initial : « À vérifier ».")
                st.rerun()
            except Exception as exc:
                st.error(f"Impossible d'ajouter ce lien : {exc}")

with st.expander("Restaurer une sauvegarde", expanded=False):
    st.warning("La restauration remplacera la base actuelle. Une copie de la base en place sera créée automatiquement avant le remplacement.")
    uploaded = st.file_uploader("Choisir une sauvegarde SQLite (.db)", type=["db", "sqlite", "sqlite3"], key="restore_upload")
    confirm_restore = st.checkbox("Je confirme vouloir remplacer la base actuelle par cette sauvegarde.", key="confirm_restore")
    if st.button("Valider et restaurer", disabled=not (uploaded and confirm_restore), type="secondary"):
        try:
            store.restore_database(uploaded.getvalue())
            st.success("Sauvegarde restaurée. Une copie de sécurité de l'ancienne base a été conservée à côté de la base active.")
            st.rerun()
        except Exception as exc:
            st.error(f"Restauration refusée : {exc}")

st.subheader("Médias et liens")

# Filtres du tableau placés au-dessus de la liste, indépendamment du dashboard.
filter_cols = st.columns([1, 1, 2])
with filter_cols[0]:
    table_type = st.selectbox("Type", ["Tous", "France", "International"], key="table_type")
with filter_cols[1]:
    table_status = st.selectbox("Statut global du média", ["Tous", "Validée", "À vérifier"], key="table_status")
with filter_cols[2]:
    search = st.text_input("Rechercher média / URL", key="table_search")

st.caption("Filtres indépendants du dashboard. Type et statut global se combinent avec une logique ET.")
visible = []
for m in media_rows:
    haystack = " ".join([m["media"]] + [l["url"] + " " + l.get("topic", "") for l in m["links"]]).lower()
    if table_type != "Tous" and m["type"] != table_type: continue
    if table_status != "Tous" and m["status"] != table_status: continue
    if search.strip() and search.strip().lower() not in haystack: continue
    visible.append(m)
st.write(f"**{len(visible)} média(s)** · **{sum(len(m['links']) for m in visible)} lien(s)** correspondant aux filtres.")

if not visible:
    st.info("Aucun média ne correspond aux filtres sélectionnés.")
for media in visible:
    with st.container(border=True):
        top = st.columns([4, 1.4, 1.8, 1.4])
        with top[0]:
            with st.expander(f"**{media['media']}** · {len(media['links'])} lien(s)", expanded=False):
                st.caption(f"Type : {media['type']}")
                for link in media["links"]:
                    st.markdown("---")
                    st.markdown(f"**{link.get('topic') or 'Lien RSS'}**  \n`{link['url']}`")
                    lc1, lc2, lc3 = st.columns([2.2, 1.2, 1.6])
                    with lc1:
                        new_url = st.text_input("URL", value=link["url"], key=f"url_{link['id']}", label_visibility="collapsed")
                        new_topic = st.text_input("Rubrique", value=link.get("topic", ""), key=f"topic_{link['id']}", label_visibility="collapsed", placeholder="Rubrique")
                    with lc2:
                        is_verified = st.checkbox("Verified", value=(link["status"] == "Validée"), key=f"link_verified_{link['id']}")
                        # La case enregistre immédiatement le statut du lien dans SQLite.
                        if is_verified != (link["status"] == "Validée"):
                            store.update_link(link["id"], status="Validée" if is_verified else "À vérifier")
                            st.rerun()
                    with lc3:
                        if st.button("Enregistrer", key=f"save_{link['id']}", use_container_width=True):
                            try:
                                store.update_link(link["id"], url=new_url, topic=new_topic)
                                st.success("Lien enregistré.")
                                st.rerun()
                            except Exception as exc: st.error(f"Modification refusée : {exc}")
                        if st.button("Supprimer le lien", key=f"delete_link_{link['id']}", use_container_width=True):
                            st.session_state[f"confirm_delete_link_{link['id']}"] = True
                        if st.session_state.get(f"confirm_delete_link_{link['id']}"):
                            st.warning("Supprimer uniquement ce lien ?")
                            yes, no = st.columns(2)
                            if yes.button("Confirmer", key=f"yes_link_{link['id']}"):
                                store.delete_link(link["id"]); st.session_state.pop(f"confirm_delete_link_{link['id']}", None); st.rerun()
                            if no.button("Annuler", key=f"no_link_{link['id']}"):
                                st.session_state.pop(f"confirm_delete_link_{link['id']}", None); st.rerun()
                st.markdown("---")
                st.markdown("**Ajouter un lien à ce média**")
                with st.form(f"add_link_to_media_{media['id']}", clear_on_submit=True):
                    inline_url = st.text_input(
                        "Nouvelle URL RSS/Atom",
                        placeholder="https://…",
                        key=f"inline_add_url_{media['id']}",
                    )
                    inline_topic = st.text_input(
                        "Rubrique (facultatif)",
                        placeholder="Ex. Économie, International…",
                        key=f"inline_add_topic_{media['id']}",
                    )
                    inline_submitted = st.form_submit_button("Ajouter au média", type="primary")
                    if inline_submitted:
                        try:
                            store.add_link(
                                media["media"],
                                media["type"],
                                inline_url,
                                inline_topic.strip() or "Flux RSS",
                            )
                            st.success(f"Lien ajouté à {media['media']} ; statut initial : « À vérifier ». ")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Impossible d'ajouter le lien : {exc}")
        with top[1]:
            st.markdown(f"**{media['type']}**")
            st.caption(f"{len(media['links'])} URL(s)")
        with top[2]:
            status_class = "valid" if media["status"] == "Validée" else "pending"
            status_dot = "●"
            st.markdown(
                f'<span class="status-pill {status_class}"><span class="status-dot">{status_dot}</span>{media["status"]}</span>',
                unsafe_allow_html=True,
            )
            pending_links = sum(l.get("status") != "Validée" for l in media["links"])
            st.caption(f"{pending_links} lien(s) à vérifier")
        with top[3]:
            if st.button("Supprimer média", key=f"delete_media_{media['id']}", use_container_width=True):
                st.session_state[f"confirm_delete_media_{media['id']}"] = True
            if st.session_state.get(f"confirm_delete_media_{media['id']}"):
                st.error(f"Supprimer {media['media']} et tous ses liens ?")
                yes, no = st.columns(2)
                if yes.button("Confirmer", key=f"yes_media_{media['id']}"):
                    store.delete_media(media["id"]); st.session_state.pop(f"confirm_delete_media_{media['id']}", None); st.rerun()
                if no.button("Annuler", key=f"no_media_{media['id']}"):
                    st.session_state.pop(f"confirm_delete_media_{media['id']}", None); st.rerun()

st.divider()
st.caption("La base SQLite est partagée avec le pipeline via source_store.py. Les statuts sont des métadonnées de gestion ; ils ne modifient pas le contenu des flux collectés.")
