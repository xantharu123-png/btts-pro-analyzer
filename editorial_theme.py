"""Sports Editorial presentation layer; no model, quote or account decisions."""
from base64 import b64encode
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def editorial_css():
    font = b64encode((Path(__file__).parent / 'assets/fonts/BarlowCondensed-ExtraBold.ttf').read_bytes()).decode('ascii')
    return '<style>@font-face{font-family:BB Sport;src:url(data:font/ttf;base64,' + font + ') format("truetype");font-weight:800;font-display:swap;}' + _CSS + '</style>'


@lru_cache(maxsize=1)
def live_pitch_css():
    """Only the live page receives the small local field illustration; no image service."""
    pitch = b64encode((Path(__file__).parent / 'assets/live_pitch.webp').read_bytes()).decode('ascii')
    return '<style>.st-key-live_detail .lv-pitch{background-image:url(data:image/webp;base64,' + pitch + ')}</style>'


_CSS = r'''
:root { --bb-ink:#18201b; --bb-muted:#687269; --bb-line:#d9ddd3;
  --bb-surface:#fffefb; --bb-canvas:#faf9f5; --bb-green:#154d39; --bb-green-soft:#e8eee5;
  --bb-editorial-yellow:#ffcf42; --bb-editorial-red:#c64140; }
html, body, [data-testid="stAppViewContainer"], .stApp, [data-testid="stMain"] {background:var(--bb-canvas) !important;color:var(--bb-ink);}
.stApp [data-testid="stMainBlockContainer"], [data-testid="stMain"] .block-container {max-width:1560px !important;padding:2.4rem 2.25rem 2rem !important;}
[data-testid="stHeader"] {height:6px !important;min-height:0 !important;max-height:6px !important;background:var(--bb-green) !important;}
[data-testid="stToolbar"], [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="collapsedControl"], .bb-context {display:none !important;}
/* Nonvisual styles/account bridges must not leave empty layout rows. */
[data-testid="stElementContainer"]:has([data-testid="stMarkdownContainer"] style) {display:none !important;}
[data-testid="stElementContainer"]:has(iframe[height="0"]) {position:absolute;height:0;width:0;overflow:hidden;}
[data-testid="stElementContainer"]:has(.se-edition) {position:fixed;top:0;left:0;right:0;z-index:990;}
.se-edition {display:flex;justify-content:space-between;gap:1rem;padding:5px 2.25rem;background:var(--bb-green);color:white;
  font-size:.66rem;line-height:1.2;letter-spacing:.15em;}
[data-testid="stMain"] h1, [data-testid="stMain"] h2, [data-testid="stMain"] h3 {font-family:'BB Sport',Impact,sans-serif !important;font-weight:800 !important;letter-spacing:-.015em !important;}
[data-testid="stMain"] h1 {font-size:clamp(3rem,4.9vw,4.7rem) !important;line-height:1.02 !important;margin:.15rem 0 !important;padding:0 !important;}
[data-testid="stMain"] h2 {font-size:1.8rem !important;} [data-testid="stMain"] h3 {font-size:1.6rem !important;}
.st-key-bb_editorial_header {border-bottom:1px solid #aeb4ac;padding:.4rem 0 .7rem;}
.st-key-bb_editorial_header p.bb-brand {font-family:Georgia,'Times New Roman',serif;font-weight:900;font-size:2.75rem !important;letter-spacing:-.075em;line-height:1.1;margin:0 !important;color:#101510;}
.bb-brand:after {content:'';display:block;width:34px;height:4px;background:var(--bb-green);margin-top:4px;}
/* One native keyboard-accessible menu; compact screens scroll the same links. */
.st-key-bb_area_nav {min-width:0;max-width:none !important;width:100% !important;}
.st-key-bb_area_nav [role="radiogroup"] {display:flex;flex-wrap:nowrap !important;gap:clamp(.25rem,1.3vw,1rem) !important;
  max-width:100%;min-width:0;overflow-x:auto;overflow-y:hidden;padding:4px 3px 8px;scrollbar-width:thin;}
.st-key-bb_area_nav :is(label[data-baseweb="radio"],label[data-testid="stRadioOption"]) {position:relative;
  display:flex;align-items:center;box-sizing:border-box;flex:0 0 auto;min-height:48px !important;margin:0 !important;
  padding:.6rem .35rem !important;background:transparent;border-bottom:3px solid transparent;white-space:nowrap;cursor:pointer;}
/* Hide only decorative circles in BaseWeb and current Streamlit/React-Aria markup. */
.st-key-bb_area_nav label[data-baseweb="radio"]>div:first-child:not(:has(input)),
.st-key-bb_area_nav label[data-testid="stRadioOption"]>div>div>div:has(+[data-testid="stMarkdownContainer"]) {display:none !important;}
.st-key-bb_area_nav :is(label[data-baseweb="radio"],label[data-testid="stRadioOption"])>div:last-child {padding-left:0 !important;}
.st-key-bb_area_nav :is(label[data-baseweb="radio"],label[data-testid="stRadioOption"]) p {margin:0 !important;
  font-size:.95rem !important;font-weight:650;color:var(--bb-muted);}
.st-key-bb_area_nav :is(label[data-baseweb="radio"],label[data-testid="stRadioOption"]):is([data-selected="true"],:has(input:checked)) {border-bottom-color:var(--bb-green);}
.st-key-bb_area_nav :is(label[data-baseweb="radio"],label[data-testid="stRadioOption"]):is([data-selected="true"],:has(input:checked)) p {color:var(--bb-green);}
.st-key-bb_area_nav :is(label[data-baseweb="radio"],label[data-testid="stRadioOption"]):is([data-focus-visible],:has(input:focus-visible)) {outline:3px solid #a67b00;outline-offset:0;border-radius:3px;}
button:focus-visible, summary:focus-visible {outline:3px solid #a67b00 !important;outline-offset:3px !important;}
[data-testid="stButton"] button, [data-testid="stFormSubmitButton"] button {min-height:44px;border-radius:6px !important;}
[data-testid="stButtonGroup"] button {min-height:44px !important;border-radius:8px !important;border-color:var(--bb-line) !important;}
[data-testid="stButtonGroup"] button[aria-checked="true"] {background:var(--bb-green) !important;color:white !important;}
[data-testid="stButtonGroup"] button[aria-checked="true"] p {color:inherit !important;}
[data-testid="stTextInput"] input, [data-baseweb="select"]>div {background:var(--bb-surface) !important;}
.st-key-editorial_auto_layout [data-testid="stHorizontalBlock"] {gap:2rem !important;align-items:flex-start;}
.st-key-editorial_auto_layout [data-testid="stHorizontalBlock"]>[data-testid="stColumn"] {min-width:0 !important;}
.se-title-mobile {display:none;}
.st-key-wettfinder_v2_sports {padding:0 !important;}
.st-key-wettfinder_v2_sports [role="radiogroup"] {gap:.45rem !important;flex-wrap:wrap;}
.st-key-wettfinder_v2_sports [data-testid="stButtonGroup"] button {background:#efeee8 !important;border:0 !important;border-radius:14px !important;padding:.55rem .85rem !important;min-height:46px !important;}
.st-key-wettfinder_v2_sports [data-testid="stButtonGroup"] button[aria-checked="true"] {background:var(--bb-green) !important;}
.st-key-wettfinder_v2_sports button p {font-size:.9rem !important;font-weight:550;}
.st-key-wettfinder_v2_sports button:before {content:'';width:19px;height:19px;display:block;margin-right:.4rem;border:1.5px solid currentColor;border-radius:50%;background:transparent;flex-shrink:0;}
.st-key-wettfinder_v2_sports button:nth-child(1):before {border-radius:4px;box-shadow:inset 0 0 0 4px #ffffff30;}
.st-key-wettfinder_v2_sports button:nth-child(2):before {background:conic-gradient(from 0deg,transparent 0 12%,currentColor 12% 22%,transparent 22% 43%,currentColor 43% 53%,transparent 53% 74%,currentColor 74% 84%,transparent 84%);}
.st-key-wettfinder_v2_sports button:nth-child(3):before {box-shadow:inset 4px 0 0 -2px currentColor,inset -4px 0 0 -2px currentColor;}
.st-key-wettfinder_v2_sports button:nth-child(4):before {background:linear-gradient(90deg,transparent 44%,currentColor 44% 54%,transparent 54%);}
.st-key-wettfinder_v2_sports button:nth-child(5):before {border-radius:50% 50% 35% 35%;transform:rotate(-25deg);}
.st-key-wettfinder_v2_sports button:nth-child(7):before {border-radius:6px;box-shadow:inset 3px 0 0 0 currentColor;}
.wf-section-heading, .wf-additional-heading {border:0 !important;margin:.3rem 0 !important;}
.st-key-wettfinder_v2_page .wf-additional-heading h2 {font-family:inherit !important;font-size:1rem !important;letter-spacing:0 !important;padding:0;margin:0;}
.st-key-wettfinder_v2_additional :is(.st-key-wettfinder_pager_top,.st-key-wettfinder_pager_bottom)[data-testid="stHorizontalBlock"] {flex-direction:row !important;gap:.25rem !important;flex-wrap:wrap;align-items:center;}
.st-key-wettfinder_v2_additional :is(.st-key-wettfinder_pager_top,.st-key-wettfinder_pager_bottom) [data-testid="stButton"] button {min-width:2.25rem;min-height:2.5rem;padding:.25rem .45rem;}
.st-key-wettfinder_v2_additional :is(.st-key-wettfinder_pager_top,.st-key-wettfinder_pager_bottom) button[data-testid="stBaseButton-primary"]:disabled {background:var(--bb-green);border-color:var(--bb-green);color:#fff;opacity:1;}
/* Closed events stay compact native disclosure rows; no detached market cards. */
[class*="st-key-wettfinder_v2_game_"] [data-testid="stExpander"] {border:1px solid var(--bb-line) !important;border-radius:7px !important;background:var(--bb-surface) !important;overflow:visible;}
[class*="st-key-wettfinder_v2_game_"] [data-testid="stExpander"]>details>summary {min-height:48px;padding:.45rem .9rem !important;color:var(--bb-ink) !important;background:transparent !important;}
[class*="st-key-wettfinder_v2_game_"] [data-testid="stExpander"]>details>summary p {font-size:.88rem !important;font-weight:650;line-height:1.4;}
[class*="st-key-wettfinder_v2_game_"] [data-testid="stExpanderDetails"] {padding:0 .95rem .65rem !important;}
[class*="st-key-wettfinder_v2_game_market_"]+[class*="st-key-wettfinder_v2_game_market_"] {border-top:1px solid var(--bb-line);}
.st-key-wettfinder_v2_page article.se-card, article.se-card {display:block !important;background:transparent !important;border:0 !important;border-radius:0 !important;padding:.65rem 0 !important;box-shadow:none !important;min-width:0;}
.se-card-top {display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:1rem;align-items:center;}
.se-card-top-market {grid-template-columns:1fr;}
.se-card-top-market .se-pick {grid-template-columns:minmax(0,1fr) 100px 90px 90px;margin:0;}
.se-card-top-market .se-pick-label {border:0;padding:.3rem 0;}
.se-card-top-market .se-number {border:0;padding:.3rem;}
.se-market-details>summary {font-size:.75rem;min-height:44px;display:flex;align-items:center;color:var(--bb-green);cursor:pointer;}
.se-market-details>summary:after {content:' +';margin-left:.3rem;}
.se-market-details[open]>summary:after {content:' −';}
.se-qa-note {font-size:.6rem !important;letter-spacing:.07em;color:var(--bb-muted);margin:0 !important;}
.se-match {display:grid;grid-template-columns:1fr auto 1fr;gap:.6rem;align-items:center;min-width:0;padding:.4rem 0 .9rem;}
.se-team {display:flex;flex-direction:column;align-items:center;text-align:center;gap:.65rem;min-width:0;}
.se-team strong {font-family:'BB Sport',Impact,sans-serif;font-size:1.65rem;line-height:1.08;overflow-wrap:anywhere;}
.se-shield {position:relative;display:grid;place-items:center;flex:0 0 94px;width:78px;height:94px;background:var(--bb-green);border:5px solid var(--bb-green);color:white;font-size:1.4rem;font-weight:800;clip-path:polygon(50% 0,100% 18%,95% 78%,50% 100%,5% 78%,0 18%);}
.se-shield:after {content:'';position:absolute;inset:4px;border:2px solid #ffffffa0;clip-path:polygon(50% 0,100% 18%,95% 78%,50% 100%,5% 78%,0 18%);}
.se-team:last-child .se-shield {background:#193a53;border-color:#193a53;}
.se-identity {display:flex;flex-direction:column;align-items:center;gap:.2rem;min-width:0;max-width:100%;}
.se-shield-image.is-loaded, .se-team:last-child .se-shield-image.is-loaded {background:var(--bb-surface);}
.se-image-initials {display:grid;place-items:center;position:absolute;inset:0;}
.se-shield-image.is-loaded .se-image-initials {visibility:hidden;}
.se-shield-image img {position:absolute;inset:0;display:block;width:100%;height:100%;min-width:0;min-height:0;opacity:0;}
.se-shield-image.is-loaded img {opacity:1;}
.se-identity:has(.se-shield-image:not(.is-loaded)) .se-image-credit {visibility:hidden;}
.se-shield-football img {box-sizing:border-box;object-fit:contain;padding:13px 10px 17px;}
.se-shield-basketball img, .se-shield-ice_hockey img, .se-shield-esports img, .se-shield-cricket img {box-sizing:border-box;object-fit:contain;padding:13px 10px 17px;}
.se-shield-tennis img {object-fit:cover;object-position:center 22%;}
.se-image-credit {display:block;max-width:78px;font-size:.75rem;line-height:1.25;color:var(--bb-muted);white-space:normal;overflow-wrap:anywhere;text-decoration:none;}
.se-image-credit:hover {text-decoration:underline;}
.se-image-credit:focus-visible {outline:2px solid #a67b00;outline-offset:2px;}
.se-match-time {display:flex;flex-direction:column;text-align:center;color:var(--bb-muted);font-size:.75rem;gap:.25rem;max-width:95px;}
.se-match-time b {font-family:'BB Sport',sans-serif;font-size:1.2rem;color:var(--bb-ink);}
.se-pick {display:grid;grid-template-columns:minmax(0,1.4fr) minmax(0,.9fr) minmax(0,.8fr) minmax(0,.8fr);gap:.5rem;margin-bottom:.4rem;align-items:stretch;}
.se-pick-label {display:flex;flex-direction:column;gap:.4rem;padding:.6rem;border:1px solid #e6e6dd;border-radius:5px;min-width:0;}
.se-pick-label span {font-size:.75rem;color:var(--bb-muted);}
.se-pick-label strong {font-family:'BB Sport',sans-serif;font-size:1.55rem;line-height:1.04;color:var(--bb-ink);overflow-wrap:anywhere;}
.se-number {display:flex;flex-direction:column;justify-content:center;gap:.4rem;padding:.5rem .3rem;border:1px solid #e6e6dd;background:transparent;border-radius:5px;text-align:center;min-width:0;}
.se-number span {font-size:.75rem;color:var(--bb-muted);letter-spacing:.06em;text-transform:uppercase;}
.se-number strong {font-family:'BB Sport',sans-serif;font-size:2.05rem;line-height:1.1;color:var(--bb-green);font-variant-numeric:tabular-nums;white-space:nowrap;}
.se-number-quote strong, .se-number-threshold strong {color:var(--bb-ink);}
.se-price-status {margin:0 0 .6rem;font-size:.8rem;line-height:1.4;color:var(--bb-muted);}
.se-price-status strong {font-weight:700;color:var(--bb-ink);}
.se-price-status.se-tone-neutral strong, .se-price-status.se-tone-positive strong {color:var(--bb-green);}
.se-price-status.se-tone-warning strong {color:#805b20;}
.se-reason {border-left:5px solid var(--bb-green);padding-left:.65rem;margin:.6rem 0;}
.se-reason h4 {font-family:'BB Sport',sans-serif !important;font-size:1.2rem !important;line-height:1.1;margin:0 0 .3rem !important;}
.se-reason p {font-size:.85rem !important;line-height:1.45;margin:.2rem 0 !important;}
.se-reason .se-reason-support {font-size:.75rem !important;color:var(--bb-green);}
.se-card .se-meta {font-size:.75rem;color:var(--bb-muted);overflow-wrap:anywhere;}
.se-card .se-event {font-family:'BB Sport',sans-serif;font-size:1.6rem;overflow-wrap:anywhere;}
.st-key-wettfinder_v2_page .se-card .wf-analysis, .se-card .wf-analysis {display:block !important;grid-column:auto !important;border:0 !important;background:transparent !important;padding:0 !important;margin:0 !important;}
.wf-analysis-short {font-size:.9rem !important;line-height:1.5 !important;}
.wf-facts {display:flex !important;flex-wrap:wrap !important;gap:.35rem !important;margin:.7rem 0 .2rem !important;}
.wf-fact {background:transparent !important;border:0 !important;border-radius:4px !important;font-size:.78rem !important;padding:.2rem .5rem !important;position:relative;max-width:100%;overflow-wrap:anywhere;}
details.wf-fact {padding:0 !important;}
.wf-fact>summary {min-height:44px;padding:.5rem;cursor:pointer;} .wf-fact>summary span {color:var(--bb-muted);}
.wf-fact-detail {max-width:100% !important;overflow-wrap:anywhere;line-height:1.5;background:var(--bb-surface);}
.wf-fact-detail p {font-size:.8rem !important;}
.wf-analysis-alert {font-size:.75rem !important;color:#805b20 !important;}
.wf-analysis-footer {display:flex !important;flex-wrap:wrap !important;align-items:center;gap:.6rem;font-size:.68rem;color:var(--bb-muted);margin:.15rem 0 !important;}
.wf-analysis-footer .wf-fact summary {padding:.2rem 0;}
.sports-form {background:transparent;padding:1rem 0 .35rem;border:0;border-top:1px solid var(--bb-line);border-radius:0;margin:.7rem 0 0;min-width:0;}
.form-heading {display:flex;align-items:center;gap:.6rem;margin-bottom:.8rem;flex-wrap:wrap;}
.form-heading h4 {font-family:'BB Sport',sans-serif !important;font-size:1.55rem !important;line-height:1.1;margin:0 !important;}
.form-heading>span {font-size:.6rem;color:var(--bb-muted);margin-left:auto;}
.form-toggle {display:flex;align-items:center;background:#edede5;border-radius:22px;position:relative;}
.form-toggle input {position:absolute;width:1px;height:1px;opacity:0;}
.form-toggle label, .form-ten-unavailable {display:grid;place-items:center;min-width:74px;height:44px;padding:0 .5rem;cursor:pointer;font-size:.8rem;font-weight:550;border-radius:22px;}
.form-ten-unavailable {opacity:.4;cursor:not-allowed;}
.form-toggle label:first-of-type, .form-toggle input:checked+label {background:var(--bb-green);color:white;}
.form-toggle:has(input[value="10"]:checked) label:first-of-type {background:transparent;color:var(--bb-ink);}
.form-toggle input:focus-visible+label {outline:3px solid #a67b00;outline-offset:2px;}
.form-window {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1.3rem;}
.form-window-10 {display:none;}
.form-goal-markets {grid-column:1/-1;min-width:0;border-top:1px solid var(--bb-line);padding-top:.8rem;}
.form-goal-markets h5 {margin:0 !important;font:600 .9rem/1.3 sans-serif !important;}
.form-goal-markets>small {color:var(--bb-muted);font-size:.68rem;}
.form-goal-markets table {width:100%;table-layout:fixed;border-collapse:collapse;margin-top:.4rem;font-size:.75rem;}
.form-goal-markets th, .form-goal-markets td {padding:.35rem .3rem;border:0;border-bottom:1px solid var(--bb-line);overflow-wrap:anywhere;}
.form-goal-markets th:first-child {width:42%;text-align:left;font-weight:500;}
.form-goal-markets th:not(:first-child), .form-goal-markets td {text-align:center;font-variant-numeric:tabular-nums;}
.sports-form:has(input[value="10"]:checked) .form-window-5 {display:none;}
.sports-form:has(input[value="10"]:checked) .form-window-10 {display:grid;}
.form-team {position:relative;min-width:0;padding:0 .1rem;} .form-team+.form-team {border-left:1px solid var(--bb-line);padding-left:1rem;}
.form-team-heading {display:flex;flex-direction:column;gap:.15rem;margin-bottom:.2rem;}
.form-team-heading strong {font-size:1rem;overflow-wrap:anywhere;} .form-team-heading>span, .form-team>small {font-size:.68rem;color:var(--bb-muted);}
.form-results {display:flex;gap:6px;flex-wrap:wrap;margin:.65rem 0 .6rem;}
.form-result {position:static !important;flex:0 0 48px;border:0 !important;}
.form-result>summary {display:flex;flex-direction:column;justify-content:center;align-items:center;gap:3px;list-style:none;width:48px;min-height:50px;border-radius:5px;cursor:pointer;color:white;line-height:1.1;}
.form-result>summary::-webkit-details-marker {display:none;} .form-result summary b {font-size:.75rem;}
.form-result summary>span {font-size:1.05rem;font-weight:650;font-variant-numeric:tabular-nums;}
.form-s>summary, .form-outcome-s {background:#27874b;} .form-u>summary, .form-outcome-u {background:var(--bb-editorial-yellow);color:#242113;}
.form-n>summary, .form-outcome-n {background:var(--bb-editorial-red);}
.form-result-detail {position:absolute;left:0;right:0;z-index:10;background:var(--bb-surface);border:1px solid var(--bb-line);box-shadow:0 8px 24px #18201b18;border-radius:6px;padding:.75rem;display:flex;flex-direction:column;gap:.3rem;margin-top:.3rem;font-size:.75rem;overflow-wrap:anywhere;}
.form-result[open]>summary {outline:2px solid var(--bb-ink);outline-offset:2px;}
.form-opponent-preview h5 {font:500 .75rem/1.3 sans-serif;margin:.6rem 0 .2rem;}
.form-opponent-preview ol, .form-opponents ol {list-style:none;padding:0;margin:0;}
.form-opponent-preview li, .form-opponents li {border-top:1px solid var(--bb-line);}
.form-opponent-row>summary {display:grid;grid-template-columns:22px minmax(0,1fr) auto 20px;gap:.45rem;align-items:center;min-height:44px;cursor:pointer;list-style:none;font-size:.88rem;}
.form-opponent-row>summary::-webkit-details-marker {display:none;}
.form-opponent-row strong {font-weight:500;overflow-wrap:anywhere;} .form-opponent-row b {font-variant-numeric:tabular-nums;font-size:.8rem;}
.form-opponent-row p {font-size:.7rem !important;color:var(--bb-muted);padding:.1rem .3rem .5rem;margin:0 !important;}
.form-opponent-mark {display:grid;place-items:center;width:20px;height:22px;background:#e5e7dd;font-size:.65rem;clip-path:polygon(0 0,100% 0,100% 75%,50% 100%,0 75%);}
.form-outcome {display:grid;place-items:center;border-radius:3px;font-size:.6rem;width:20px;height:20px;color:white;} .form-outcome-u {color:#242113;}
.form-opponents>summary {font-size:.73rem;color:var(--bb-green);cursor:pointer;min-height:44px;display:flex;align-items:center;}
.form-opponents>summary:after {content:' +';margin-left:.3rem;} .form-opponents[open]>summary:after {content:' −';}
.st-key-editorial_daily3_rail, .st-key-editorial_tennis_rail {border:1px solid var(--bb-line);border-radius:6px;overflow:hidden;background:var(--bb-surface);padding:0 0 .6rem;}
.st-key-editorial_daily3_cover {position:relative;overflow:hidden;background:var(--bb-green);}
.st-key-editorial_daily3_cover [data-testid="stImage"] img {height:280px !important;object-fit:cover;}
.st-key-editorial_daily3_rail [data-testid="stImage"] button, .st-key-editorial_tennis_rail [data-testid="stImage"] button {display:none !important;}
.st-key-editorial_daily3_cover [data-testid="stElementContainer"]:has(.se-cover-content) {position:absolute;inset:0;}
.se-cover-content {box-sizing:border-box;height:280px;padding:1.3rem;display:flex;flex-direction:column;justify-content:center;background:linear-gradient(0deg,#062c22e8,#062c2230);color:white;}
.se-cover-tag {align-self:flex-start;background:var(--bb-editorial-yellow);color:#101510;font-size:.8rem;font-weight:800;padding:.45rem .7rem;border-radius:5px;margin-bottom:1rem;}
.se-cover-content h2 {font-family:'BB Sport',sans-serif;font-size:3.2rem !important;line-height:.99 !important;padding:0 !important;margin:0 !important;color:white;}
.se-cover-content p {color:white;font-size:.88rem !important;margin:.7rem 0 0 !important;line-height:1.45;}
.se-rail-choice {display:flex;align-items:flex-start;gap:.65rem;border-bottom:1px solid var(--bb-line);padding:.85rem 1rem;}
.se-choice-rank {display:grid;place-items:center;flex:0 0 30px;width:30px;height:30px;border-radius:50%;background:var(--bb-green);color:white;font-size:.9rem;}
.se-rail-choice>div {display:flex;flex-direction:column;gap:.3rem;min-width:0;}
.se-rail-choice strong {font-size:.88rem;line-height:1.3;overflow-wrap:anywhere;} .se-rail-choice div>span {font-size:.8rem;line-height:1.4;}
.st-key-editorial_daily3_rail [data-testid="stCaptionContainer"], .st-key-editorial_daily3_rail [data-testid="stButton"], .st-key-editorial_tennis_rail [data-testid="stButton"] {padding:0 1rem;}
.st-key-editorial_daily3_rail [data-testid="stButton"] button {background:var(--bb-editorial-yellow);border:0 !important;color:var(--bb-ink);font-weight:650;}
.st-key-editorial_tennis_rail [data-testid="stImage"] img {height:165px !important;object-fit:cover;}
.se-tennis-tag {background:#e2ecd4;font-size:.8rem !important;font-weight:800;padding:.55rem 1rem;margin:0 !important;display:flex;justify-content:space-between;}
.se-tennis-tag span {font-size:.65rem;font-weight:500;text-transform:uppercase;}
.se-tennis-copy {padding:.8rem 1rem .2rem;} .se-tennis-copy h3 {font-size:1.7rem !important;line-height:1.06 !important;margin:0 0 .4rem !important;overflow-wrap:anywhere;}
.se-tennis-copy p {font-size:.82rem !important;color:var(--bb-muted);margin:.3rem 0 !important;}
.st-key-daily3_choices_layout .se-card-top, .st-key-daily3_choices_layout .form-window {grid-template-columns:1fr;}
.st-key-daily3_choices_layout .form-team+.form-team {border-left:0;padding-left:0;border-top:1px solid var(--bb-line);padding-top:.8rem;}
.st-key-riskobet_summary {background:var(--bb-green-soft) !important;border-color:var(--bb-line) !important;border-radius:6px !important;}
.st-key-riskobet_summary p {color:var(--bb-ink) !important;}
.st-key-riskobet_page .rb-card, .st-key-riskobet_page .rb-row {border-color:var(--bb-line) !important;background:var(--bb-surface) !important;border-radius:7px !important;box-shadow:none !important;}
.st-key-riskobet_page .rb-card .rb-event {font-family:'BB Sport',sans-serif !important;font-size:1.7rem !important;}
.st-key-riskobet_page .rb-pick {background:var(--bb-green-soft) !important;color:var(--bb-green) !important;border-radius:5px;}
.st-key-riskobet_page .rb-primary-probability {color:var(--bb-green) !important;}
.st-key-riskobet_page .rb-probabilities strong {font-family:'BB Sport',sans-serif !important;font-size:2rem !important;}
.st-key-riskobet_page .rb-reasons {background:transparent !important;border-color:var(--bb-line) !important;}
.st-key-riskobet_page .rb-reasons h4 {font-family:'BB Sport',sans-serif !important;font-size:1.2rem !important;}
/* Spielfeldrand. No styles outside the viewer-driven live canvas are changed. */
.stApp [data-testid="stMainBlockContainer"]:has(.st-key-live_page) {max-width:none !important;}
.st-key-live_page {--lv-forest:#0d4733;--lv-tint:#e5f1e3;--lv-navy:#101d30;
  --lv-line:#c6d1cf;--lv-clock:#914000;min-width:0;width:100%;max-width:100%;color:var(--lv-navy);}
/* Streamlit subtracts one paragraph margin even when the markdown only contains
   our HTML. Keep the complete mast, heading and league stripes in normal flow. */
.st-key-live_page [data-testid="stMarkdownContainer"]:has(.bb-live-mast),
.st-key-live_board [data-testid="stMarkdownContainer"]:has([class^="lv-"]) {margin-bottom:0 !important;}
.st-key-live_page .bb-live-mast {display:flex;align-items:center;gap:clamp(.7rem,1.5vw,1.6rem);
  padding:.7rem clamp(.85rem,1.6vw,1.65rem);min-width:0;color:#fff;background:var(--lv-forest);}
.st-key-live_page .bb-live-mast__brand,.st-key-live_page .bb-live-mast h1 {
  font:italic 800 clamp(1.55rem,3.1vw,3.4rem)/1.05 'BB Sport',sans-serif !important;
  margin:0 !important;padding:0 !important;color:white !important;}
.st-key-live_page .bb-live-mast__brand {display:flex;align-items:center;gap:.55rem;flex-shrink:0;}
.st-key-live_page .bb-live-mast__brand b {background:#d0ecc9;color:#143e22;padding:.05em .25em;border-radius:4px;font-size:.64em;}
.st-key-live_page .bb-live-mast h1 {border-left:1px solid #90ab9d;padding-left:clamp(.65rem,1.3vw,1.35rem) !important;}
.st-key-live_page .bb-live-mast time {margin-left:auto;text-align:right;font-weight:650;font-size:clamp(.8rem,1.2vw,1.15rem);}
.st-key-live_board {width:100%;max-width:100%;min-width:0;background:#fff;color:var(--lv-navy);}
.st-key-live_board[data-testid="stVerticalBlock"], .st-key-live_board > [data-testid="stVerticalBlock"] {
  display:grid;grid-template-columns:minmax(0,62fr) minmax(0,38fr);
  align-items:start;gap:0;
}
.st-key-live_scoreboard,.st-key-live_detail {box-sizing:border-box;min-width:0;overflow-wrap:anywhere;}
.st-key-live_board > [data-testid="stLayoutWrapper"]:has(> :is(.st-key-live_detail,.st-key-live_scoreboard)) {display:contents;}
.st-key-live_scoreboard {padding:clamp(.65rem,1.2vw,1.2rem);gap:.5rem !important;}
.st-key-live_detail {border-left:1px solid var(--lv-line);padding:clamp(.9rem,1.6vw,1.8rem);
  position:sticky;top:1.75rem;background:white;gap:clamp(.8rem,1.35vw,1.4rem) !important;}
.st-key-live_board .lv-list-title {display:flex;align-items:baseline;flex-wrap:wrap;gap:.3rem .9rem;}
.st-key-live_board .lv-list-title h2 {line-height:1.05 !important;margin:0 !important;padding:0 !important;font-size:clamp(1.8rem,2.65vw,2.7rem) !important;}
.st-key-live_board .lv-list-title > span,.st-key-live_board .lv-meta small {color:#4b5b64;font-size:.88rem;}
.st-key-live_scoreboard_matches[data-testid="stVerticalBlock"],.st-key-live_scoreboard_matches > [data-testid="stVerticalBlock"] {gap:0 !important;}
.st-key-live_board .lv-head,.st-key-live_scoreboard_matches button p {
  display:grid;grid-template-columns:minmax(0,2.3fr) minmax(3rem,.45fr) minmax(3.45rem,.58fr) minmax(0,1.45fr);
  align-items:center;column-gap:clamp(.35rem,.65vw,.85rem);text-align:left;}
.st-key-live_board .lv-head {font-size:.82rem;color:#344956;font-weight:600;border-block:1px solid var(--lv-line);padding:.5rem .7rem;}
.st-key-live_board .lv-league {display:flex;align-items:center;gap:.55rem;background:#e4ece4;color:#172d25;border-radius:5px;
  padding:.24rem .65rem;margin:.48rem 0 .1rem;font:800 clamp(1.03rem,1.4vw,1.35rem)/1.25 'BB Sport',sans-serif;}
.st-key-live_board .lv-league img {height:1em;width:auto;max-width:1.65em;object-fit:contain;}
.st-key-live_scoreboard_matches [data-testid="stButton"] button {
  justify-content:flex-start;text-align:left;display:flex;width:100%;min-height:44px !important;height:auto;
  box-sizing:border-box;padding:.26rem .65rem;border:1px solid transparent;border-bottom-color:var(--lv-line);
  border-radius:0 !important;background:#fff;color:var(--lv-navy);white-space:normal;overflow-wrap:anywhere;}
.st-key-live_scoreboard_matches [data-testid="stButton"] button:hover {background:#f2f6f2;}
.st-key-live_scoreboard_matches [data-testid="stButton"] button[data-testid="stBaseButton-primary"] {
  border:2px solid #286641;background:#eef8eb;color:#10291d;border-radius:5px !important;padding-inline:calc(.65rem - 1px);}
.st-key-live_scoreboard_matches [data-testid="stButton"] button:focus-visible {
  outline:3px solid #ae6300 !important;outline-offset:1px !important;z-index:1;}
.st-key-live_scoreboard_matches button span[data-has-shortcut],
.st-key-live_scoreboard_matches button [data-testid="stMarkdownContainer"] {display:block;flex:1 1 100%;min-width:0;width:100%;max-width:100%;}
.st-key-live_scoreboard_matches button p {width:100%;min-width:0;font-size:.91rem;line-height:1.25;margin:0;font-variant-numeric:tabular-nums;}
.st-key-live_scoreboard_matches button p > :is(strong,em) {font:800 clamp(1.07rem,1.5vw,1.42rem)/1.16 'BB Sport',sans-serif;color:inherit;min-width:0;}
.st-key-live_scoreboard_matches button p > em {font-style:normal;font-size:clamp(1.18rem,1.8vw,1.6rem);}
.st-key-live_scoreboard_matches button p > code {background:#ffecd6;color:var(--lv-clock);border-radius:4px;justify-self:start;
  font:800 1.04rem/1.15 'BB Sport',sans-serif;padding:.15rem .34rem;}
.st-key-live_scoreboard_matches button p > span {color:#40505b !important;overflow-wrap:anywhere;min-width:0;}
.st-key-live_scoreboard_matches button p > span:has(strong) {color:#174f29 !important;}
.st-key-live_detail .lv-inspector-kicker {display:flex;justify-content:space-between;align-items:center;gap:.55rem;color:#40505b;font-size:.93rem;}
.st-key-live_detail .lv-inspector-kicker b {color:#234c2a;background:#e0f1da;padding:.16rem .48rem;border-radius:4px;}
.st-key-live_detail .lv-scoreline {display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:center;
  gap:clamp(.45rem,1vw,1rem);font:800 clamp(1.45rem,3.1vw,3.5rem)/1 'BB Sport',sans-serif;}
.st-key-live_detail .lv-scoreline >span {min-width:0;overflow-wrap:anywhere;}
.st-key-live_detail .lv-scoreline >span:last-child {text-align:right;}
.st-key-live_detail .lv-card-fact {display:block;margin-top:.3rem;color:#a32626;font:700 .88rem/1.2 sans-serif;}
.st-key-live_detail .lv-scoreline >b {background:#0b3e27;border-radius:6px;color:#fff;text-align:center;
  padding:.12em .24em;font-variant-numeric:tabular-nums;letter-spacing:.015em;}
.st-key-live_detail .lv-clock {position:relative;display:grid;gap:.32rem;padding-bottom:1.75rem;}
.st-key-live_detail .lv-clock-labels {display:flex;justify-content:space-between;font-size:.75rem;color:#435260;}
.st-key-live_detail .lv-clock progress {width:100%;height:.6rem;appearance:none;border:0;border-radius:12px;
  overflow:hidden;color:#22613b;background:#d9dfde;}
.st-key-live_detail .lv-clock progress::-webkit-progress-bar {background:#d9dfde;}
.st-key-live_detail .lv-clock progress::-webkit-progress-value {background:#22613b;}
.st-key-live_detail .lv-clock progress::-moz-progress-bar {background:#22613b;}
.st-key-live_detail .lv-clock-now {position:absolute;bottom:0;left:clamp(1.7rem,var(--lv-progress,50%),calc(100% - 1.7rem));
  transform:translateX(-50%);color:white;background:#9e4700;border-radius:5px;padding:.1rem .42rem;
  font:800 1.05rem/1.2 'BB Sport',sans-serif;}
.st-key-live_detail .lv-pick,.st-key-live_detail .lv-no-pick {display:flex;align-items:center;justify-content:space-between;gap:.75rem;
  padding:clamp(.75rem,1.2vw,1.2rem);border-radius:7px;background:#e2f0de;color:#103e23;}
.st-key-live_detail .lv-no-pick {background:#f0f3f2;color:#40515a;}
.st-key-live_detail .lv-pick small,.st-key-live_detail .lv-no-pick small,.st-key-live_detail .lv-meta small,.st-key-live_detail .lv-meta b {display:block;}
.st-key-live_detail .lv-pick small,.st-key-live_detail .lv-no-pick small {font-size:.8rem;line-height:1.25;text-transform:uppercase;font-weight:650;}
.st-key-live_detail .lv-pick strong,.st-key-live_detail .lv-percent b {display:block;
  font:800 clamp(1.55rem,2.9vw,3.1rem)/1.1 'BB Sport',sans-serif;}
.st-key-live_detail .lv-no-pick strong {font:800 1.45rem/1.15 'BB Sport',sans-serif;}
.st-key-live_detail .lv-percent {flex:0 0 auto;border-left:1px solid #88a68a;padding-left:.85rem;color:#123d22;}
.st-key-live_detail .lv-pitch {display:grid;place-items:center;width:100%;aspect-ratio:2.4;border-radius:6px;background-color:#265836;
  background-size:100% 100%;background-repeat:no-repeat;}
.st-key-live_detail .lv-pitch-minute {font:800 clamp(1.3rem,2vw,2rem)/1 'BB Sport',sans-serif;color:#fff;text-shadow:0 1px 3px #143a1e;}
.st-key-live_detail table.lv-stats {width:100%;margin:.75rem 0 .55rem;table-layout:fixed;border-collapse:collapse;
  color:var(--lv-navy);font-variant-numeric:tabular-nums;}
.st-key-live_detail .lv-stats caption {caption-side:top;text-align:left;padding:0 0 .35rem;color:var(--lv-navy);
  font:800 1.35rem/1.1 'BB Sport',sans-serif;}
.st-key-live_detail .lv-stats :is(th,td) {border:0;border-bottom:1px solid var(--lv-line);background-color:transparent;
  padding:.28rem .35rem;text-align:center;vertical-align:middle;line-height:1.22;overflow-wrap:anywhere;}
.st-key-live_detail .lv-stats thead th {font-size:.82rem;color:#284b39;font-weight:700;background:#edf3ee;}
.st-key-live_detail .lv-stats thead th:nth-child(2) {width:46%;color:#4d5a62;font-weight:500;}
.st-key-live_detail .lv-stats thead th:last-child {color:#245675;}
.st-key-live_detail .lv-stats tbody th {font-size:.84rem;font-weight:550;}
.st-key-live_detail .lv-stats td {position:relative;font-size:.99rem;font-weight:750;}
.st-key-live_detail .lv-stats td[style]::after {content:"";display:block;height:3px;margin:.12rem 0 0;border-radius:2px;
  background:linear-gradient(to left,#287447 var(--lv-share),#e3e9e6 var(--lv-share));}
.st-key-live_detail .lv-stats td[style]:last-child::after {
  background:linear-gradient(to right,#386f91 var(--lv-share),#e3e9e6 var(--lv-share));}
.st-key-live_detail .lv-stats-empty {padding:.55rem 0;color:#4b5b64;font-size:.86rem;}
.st-key-live_detail .lv-meta {display:grid;grid-template-columns:.7fr .7fr minmax(0,1.6fr);border-top:1px solid var(--lv-line);padding:.8rem 0 .1rem;}
.st-key-live_detail .lv-meta>div {padding-inline:.65rem;min-width:0;}
.st-key-live_detail .lv-meta>div+div {border-left:1px solid var(--lv-line);}
.st-key-live_detail .lv-meta b {font:800 clamp(1rem,1.4vw,1.3rem)/1.18 'BB Sport',sans-serif;}
@media(max-width:820px) {
  .st-key-live_board[data-testid="stVerticalBlock"], .st-key-live_board > [data-testid="stVerticalBlock"] {
    grid-template-columns:minmax(0,1fr);gap:.65rem;
  }
  .st-key-live_scoreboard {grid-row:2;}
  .st-key-live_detail {grid-row:1;position:static;border-left:0;border-bottom:1px solid var(--lv-line);padding:.85rem;gap:.6rem !important;}
  .st-key-live_detail .lv-pitch {display:none;}
  .st-key-live_detail .lv-scoreline {font-size:clamp(1.45rem,5vw,2.6rem);}
  .st-key-live_detail .lv-clock {padding-bottom:1.35rem;}
}
@media(max-width:580px) {
  .st-key-live_page .bb-live-mast {flex-wrap:wrap;gap:.35rem .6rem;padding:.65rem .7rem;}
  .st-key-live_page .bb-live-mast h1 {font-size:1.45rem !important;}
  .st-key-live_page .bb-live-mast time {width:100%;font-size:.75rem;text-align:left;}
  .st-key-live_scoreboard {padding:.55rem .4rem;}
  .st-key-live_board .lv-head {display:none;}
  .st-key-live_scoreboard_matches button p {grid-template-columns:minmax(0,1fr) auto auto;
    grid-template-areas:"match score minute" "tip tip tip";gap:.22rem .42rem;}
  .st-key-live_scoreboard_matches button p > strong {grid-area:match;}
  .st-key-live_scoreboard_matches button p > em {grid-area:score;}
  .st-key-live_scoreboard_matches button p > code {grid-area:minute;}
  .st-key-live_scoreboard_matches button p >span {grid-area:tip;font-size:.82rem;}
  .st-key-live_detail .lv-meta {padding:.5rem 0 0;}
}
@media(max-width:1100px) and (min-width:761px) {
  .se-card-top {grid-template-columns:1fr;} .se-match {max-width:420px;width:100%;margin:auto;}
  .form-window {grid-template-columns:1fr;} .form-team+.form-team {border-left:0;padding-left:0;border-top:1px solid var(--bb-line);padding-top:.8rem;}
  .se-cover-content h2 {font-size:2.2rem !important;}
}
@media(max-width:1023px) {
  .st-key-daily3_choices_layout [data-testid="stHorizontalBlock"] {flex-direction:column !important;}
  .st-key-daily3_choices_layout [data-testid="stHorizontalBlock"]>[data-testid="stColumn"] {width:100% !important;flex:1 1 100% !important;min-width:0 !important;}
}
@media(max-width:760px) {
  [data-testid="stElementContainer"]:has(.se-edition) {display:none;}
  .stApp [data-testid="stMainBlockContainer"], [data-testid="stMain"] .block-container {padding:.7rem .9rem calc(1.2rem + env(safe-area-inset-bottom, 0px)) !important;}
  [data-testid="stMain"] h1 {font-size:3.3rem !important;} .se-title-desktop {display:none;}.se-title-mobile {display:inline;}
  .st-key-bb_editorial_header {padding:.25rem 0 .6rem;} .st-key-bb_editorial_header p.bb-brand {font-size:2.65rem !important;}
  .st-key-editorial_auto_layout [data-testid="stHorizontalBlock"] {flex-direction:column !important;gap:1rem !important;}
  .st-key-editorial_auto_layout [data-testid="stHorizontalBlock"]>[data-testid="stColumn"] {width:100% !important;flex:1 1 100% !important;min-width:0 !important;}
  .st-key-wettfinder_v2_sports [role="radiogroup"] {flex-wrap:nowrap !important;overflow:auto;max-width:100%;padding:3px 0 7px;}
  .st-key-wettfinder_v2_sports [data-testid="stButtonGroup"] button {flex-shrink:0;white-space:nowrap;padding:.45rem .75rem !important;}
  .se-card-top {grid-template-columns:1fr;gap:.3rem;} .se-team strong {font-size:1.5rem;}
  .se-shield {flex-basis:70px;width:60px;height:70px;font-size:1.1rem;} .se-match {padding:.5rem 0 .2rem;}
  .se-shield-football img {padding:9px 7px 13px;} .se-image-credit {max-width:60px;font-size:.75rem;}
  .se-shield-basketball img, .se-shield-ice_hockey img, .se-shield-esports img, .se-shield-cricket img {padding:9px 7px 13px;}
  .se-match-time {font-size:.75rem;max-width:72px;}
  .se-pick {grid-template-columns:minmax(0,1.3fr) minmax(0,.9fr) minmax(0,.8fr) minmax(0,.8fr);gap:.4rem;}
  .se-card-top-market .se-pick {grid-template-columns:minmax(0,1.3fr) minmax(0,.9fr) minmax(0,.8fr) minmax(0,.8fr);}
  .se-pick-label {padding:.55rem .45rem;background:var(--bb-green-soft);border:0;}
  .se-pick-label strong {font-size:1.35rem;} .se-number strong {font-size:1.5rem;}
  .se-number span {font-size:.75rem;letter-spacing:0;}
  .se-reason h4 {font-size:1.2rem !important;} .se-reason p {font-size:.8rem !important;}
  .form-window {grid-template-columns:1fr;gap:1rem;} .form-team+.form-team {border-left:0;padding-left:0;border-top:1px solid var(--bb-line);padding-top:.8rem;}
  .form-heading {gap:.4rem;} .form-heading h4 {font-size:1.4rem !important;}
  .form-heading>span {width:100%;order:3;margin:0;} .form-toggle {margin-left:auto;}
  .form-toggle label, .form-ten-unavailable {min-width:62px;font-size:.73rem;}
  .form-results {gap:5px;} .form-result, .form-result>summary {width:46px;flex-basis:46px;}
  .st-key-editorial_daily3_cover [data-testid="stImage"] img, .se-cover-content {height:240px !important;}
  .se-cover-content {padding:1rem;}
  .se-cover-content h2 {font-size:2.6rem !important;}
  .se-cover-tag {margin-bottom:.65rem;}
  [class*="st-key-wettfinder_v2_game_"] [data-testid="stExpanderDetails"] {padding:0 .65rem .5rem !important;}
  [class*="st-key-wettfinder_v2_game_"] [data-testid="stExpander"]>details>summary p {font-size:.85rem !important;}
}
@media(max-width:360px) {
  .stApp [data-testid="stMainBlockContainer"], [data-testid="stMain"] .block-container {padding-left:.65rem !important;padding-right:.65rem !important;}
  .form-results {gap:4px;} .form-result, .form-result>summary {width:44px;flex-basis:44px;}
  .form-toggle label, .form-ten-unavailable {min-width:56px;} .form-heading h4 {font-size:1.2rem !important;}
  .se-team strong {font-size:1.25rem;}
  .se-cover-content h2 {font-size:2.3rem !important;}
}
'''
