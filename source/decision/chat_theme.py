"""Viewport-bounded Streamlit workbench. No JavaScript or extra dependencies.

Pixel heights in chat_app are native fallback bounds. Keyed container *parents*
are constrained here as well as their content: a content-sized layout wrapper
otherwise retains the min-content size of a long transcript (the v9 bug).
"""
WORKBENCH_CSS = '''<style>
:root{color-scheme:light;--mg-ink:#1d2e4c;--mg-muted:#6b7a93;--mg-line:#dde5f0;--mg-blue:#3465df;--mg-teal:#138c91;--mg-amber:#b77a16;--mg-soft:#f1f5fb}
.stApp{background:radial-gradient(ellipse at 85% 0%,#edf5f8 0%,#f8fafc 52%,#f2f6fb 100%);color:var(--mg-ink)}
html{font-size:16px}.stApp,[data-testid=stMarkdownContainer] p,[data-testid=stMarkdownContainer] li{font-size:15px;line-height:1.75}
[data-testid=stCaptionContainer] p{font-size:13px!important;line-height:1.65!important;color:var(--mg-muted)}
h1{font-size:28px!important}h2{font-size:22px!important}h3{font-size:19px!important}
header[data-testid=stHeader]{background:transparent;height:40px}#MainMenu,footer{visibility:hidden}
/* Workbench only: the legacy workbench exits before importing this stylesheet. */
[data-testid=stAppViewContainer]{height:100dvh;overflow:hidden}
[data-testid=stMain]{height:100dvh;overflow:hidden!important}
[data-testid=stMainBlockContainer]{height:100dvh;max-width:none;box-sizing:border-box;padding:44px 20px 16px!important;overflow:hidden}
[data-testid=stMainBlockContainer]>[data-testid=stVerticalBlock]{height:100%!important;min-height:0;gap:12px!important}
[data-testid=stMainBlockContainer]>[data-testid=stVerticalBlock]>[data-testid=stElementContainer]:has(style):not(:has(.mg-topbar)){display:none}
/* The root workspace and every intervening flex wrapper must be shrinkable. */
[data-testid=stLayoutWrapper]:has(>.st-key-mg_workspace),.st-key-mg_workspace{height:100%!important;min-height:0!important;max-height:100%;overflow:hidden!important;flex:1 1 0!important;padding:0!important;margin:0!important}
.st-key-mg_workspace>[data-testid=stLayoutWrapper],.st-key-mg_workspace>[data-testid=stHorizontalBlock],.st-key-mg_workspace>[data-testid=stVerticalBlock],.st-key-mg_workspace>[data-testid=stLayoutWrapper]>[data-testid=stHorizontalBlock]{height:100%!important;min-height:0!important;max-height:100%;overflow:hidden;flex:1 1 0!important}
.st-key-mg_workspace>[data-testid=stHorizontalBlock],.st-key-mg_workspace>[data-testid=stLayoutWrapper]>[data-testid=stHorizontalBlock]{align-items:stretch;flex-wrap:nowrap!important;gap:16px!important}
.st-key-mg_workspace>[data-testid=stHorizontalBlock]>[data-testid=stColumn],.st-key-mg_workspace>[data-testid=stLayoutWrapper]>[data-testid=stHorizontalBlock]>[data-testid=stColumn]{min-width:0!important;height:100%!important;min-height:0;overflow:hidden}
.st-key-mg_workspace [data-testid=stColumn]>[data-testid=stVerticalBlock]:has(.st-key-mg_chat_pane),.st-key-mg_workspace [data-testid=stColumn]>[data-testid=stVerticalBlock]:has(.st-key-mg_api_pane),.st-key-mg_workspace [data-testid=stColumn]>[data-testid=stVerticalBlock]:has(.st-key-mg_right_pane){height:100%!important;min-height:0;gap:0}
/* Cover current layout wrappers and older Streamlit bordered wrappers. */
[data-testid=stLayoutWrapper]:has(>.st-key-mg_chat_pane),[data-testid=stLayoutWrapper]:has(>.st-key-mg_right_pane),[data-testid=stLayoutWrapper]:has(>.st-key-mg_api_pane),[data-testid=stLayoutWrapper]:has(>.st-key-mg_monitor_card),[data-testid=stLayoutWrapper]:has(>.st-key-mg_results_card),[data-testid=stLayoutWrapper]:has(>.st-key-mg_transcript),[data-testid=stLayoutWrapper]:has(>.st-key-mg_monitor),[data-testid=stLayoutWrapper]:has(>.st-key-mg_results){height:100%!important;min-height:0!important;max-height:100%;overflow:hidden!important;flex:1 1 0!important}
.st-key-mg_chat_pane,.st-key-mg_api_pane,.st-key-mg_right_pane,.st-key-mg_monitor_card,.st-key-mg_results_card{height:100%!important;min-height:0!important;max-height:100%;padding:0!important;margin:0!important;box-sizing:border-box;overflow:hidden!important}
.st-key-mg_chat_pane,.st-key-mg_monitor_card,.st-key-mg_results_card,.st-key-mg_api_pane{background:#fff;border:1px solid var(--mg-line)!important;border-radius:18px;box-shadow:0 4px 22px #19356708}
.st-key-mg_chat_pane[data-testid=stVerticalBlock],.st-key-mg_chat_pane>[data-testid=stVerticalBlock]{display:grid!important;grid-template-rows:auto minmax(0,1fr) auto;gap:0!important;min-height:0;height:100%}
.st-key-mg_right_pane[data-testid=stVerticalBlock],.st-key-mg_right_pane>[data-testid=stVerticalBlock]{display:grid!important;grid-template-rows:minmax(0,47fr) minmax(0,53fr);gap:16px!important;height:100%;min-height:0}
.st-key-mg_monitor_card[data-testid=stVerticalBlock],.st-key-mg_monitor_card>[data-testid=stVerticalBlock],.st-key-mg_results_card[data-testid=stVerticalBlock],.st-key-mg_results_card>[data-testid=stVerticalBlock]{display:grid!important;grid-template-rows:auto minmax(0,1fr);gap:0!important;height:100%;min-height:0}
.st-key-mg_transcript,.st-key-mg_monitor,.st-key-mg_results{height:100%!important;min-height:0!important;max-height:100%;overflow:auto!important;overscroll-behavior:contain;scrollbar-gutter:stable;box-sizing:border-box;padding:18px!important;margin:0!important;gap:14px!important;border:none!important;flex:1 1 0!important}
.st-key-mg_transcript>[data-testid=stVerticalBlock],.st-key-mg_monitor>[data-testid=stVerticalBlock],.st-key-mg_results>[data-testid=stVerticalBlock]{height:auto!important;min-height:0}
.st-key-mg_api_pane{overflow:auto!important;overscroll-behavior:contain;padding:24px!important}
/* Composer is the last grid row, never overlaid on a message. */
[data-testid=stLayoutWrapper]:has(>.st-key-mg_composer){height:auto!important;flex:0 0 auto!important;min-height:0}
.st-key-mg_composer{padding:12px 16px!important;margin:0!important;background:linear-gradient(125deg,#f6f9ff,#f0f8f8);border-top:1px solid var(--mg-line);gap:6px!important;min-height:0;max-height:40dvh;overflow:auto}
.st-key-mg_composer [data-testid=stChatInput]{background:#fff;border:1px solid #cfdcf1;border-radius:15px;box-shadow:0 2px 10px #2e5d9b09;padding:6px}
.st-key-mg_composer textarea{font-size:15px!important;max-height:120px!important;background:#fff;color:var(--mg-ink)}
.st-key-mg_composer [data-testid=stStatusWidget]{max-height:130px;overflow:auto}
[data-testid=stChatInputFileUploadButton] svg{color:var(--mg-blue)}
[data-testid=stChatMessage]{padding:17px!important;border-radius:15px;border:1px solid #e3eaf5;background:#edf3ff;margin:0 0 12px!important;min-width:0;flex-shrink:0}
[data-testid=stChatMessage]:has([data-testid=stChatMessageAvatarAssistant]){background:#fff;border-color:#e4eaf2}
[data-testid=stChatMessageContent]{min-width:0;overflow-wrap:anywhere}
[data-testid=stMarkdownContainer] table{display:block;max-width:100%;overflow-x:auto;font-size:14px;line-height:1.65;border-collapse:collapse}
[data-testid=stMarkdownContainer] th{background:#edf3fc;color:#294d7d;font-weight:600}
[data-testid=stMarkdownContainer] td,[data-testid=stMarkdownContainer] th{border-color:#e0e7f1;padding:9px 11px}
[data-testid=stMarkdownContainer] tbody tr:nth-child(even){background:#f7f9fd}
[data-testid=stMarkdownContainer] a{color:#3564d4;text-decoration-thickness:1px;text-underline-offset:3px}
[data-testid=stMarkdownContainer] blockquote{border-color:#46a6a8;background:#f1f9f8;padding:12px 16px;border-radius:0 10px 10px 0}
[data-testid=stExpander]{border-color:#dfe7f2;border-radius:11px;background:#fff}
.stButton button,.stDownloadButton button{border:1px solid #d9e3f1;border-radius:11px;background:#fff;transition:background .15s,border-color .15s;min-height:40px}
.stButton button:hover,.stDownloadButton button:hover{border-color:#9eb5e5;color:#254fb9;background:#f0f5ff}
.stButton button[kind=primary],button[data-testid=stBaseButton-primary]{background:#3465df;color:white;border-color:#3465df}
.stButton button p,.stDownloadButton button p,[data-testid=stExpander] summary p,[data-testid=stWidgetLabel] p{font-size:14px!important}
[data-baseweb=tab-list]{gap:18px;border-bottom:1px solid #e4eaf2}
[data-baseweb=tab]{color:#65748c;font-size:14px}
[data-baseweb=tab][aria-selected=true]{color:#11868b;font-weight:600}
[data-baseweb=tab-highlight]{background:#16989a}
[data-testid=stAlert]{border-radius:12px;border:1px solid #d9e5fa;background:#eef4ff}
[data-testid=stCode]{max-height:240px;overflow:auto;border-radius:10px}
/* Light navigation with readable slate text. */
[data-testid=stSidebar]{background:linear-gradient(165deg,#f4f7fb,#edf3f6);border-right:1px solid #dde6ed;color:#334760}
[data-testid=stSidebar] [data-testid=stSidebarContent]{overflow-y:auto;overscroll-behavior:contain}
[data-testid=stSidebar] [data-testid=stMarkdownContainer]{color:#334760}
[data-testid=stSidebar] [data-testid=stCaptionContainer] p,[data-testid=stSidebar] .mg-note{color:#738398!important}
[data-testid=stSidebar] [data-testid=stWidgetLabel] p{color:#53667f}
[data-testid=stSidebar] .stButton button{background:#fff;border-color:#d7e2ed;color:#3c536f;box-shadow:0 2px 5px #243d5e03}
[data-testid=stSidebar] .stButton button:hover{background:#eaf2f8;border-color:#a9c4d4}
[data-testid=stSidebar] [data-testid=stExpander]{background:#ffffff80;border-color:#dbe4ee}
[data-testid=stSidebar] [data-testid=stExpander] summary{color:#4d617b}
[data-testid=stSidebar] hr{border-color:#dce5ed}
[data-testid=stSidebar] [data-baseweb=select]{color:#334760}
.mg-brand{display:flex;align-items:center;gap:12px;margin:4px 0 24px}.mg-logo{width:46px;height:46px;object-fit:contain;flex:none}
.mg-brand strong{font-size:23px;letter-spacing:-.6px;color:#2d445e}.mg-brand small{display:block;font-size:13px;color:#8090a4;margin-top:2px}
.mg-connection{font-size:13px;line-height:1.8;color:#33877f;margin:14px 0 12px}
.mg-note{font-size:13px;line-height:1.8;color:var(--mg-muted)}
.mg-topbar{height:38px;display:flex;align-items:center;justify-content:space-between;gap:12px;color:#223a5c}
.mg-topbar>div{display:flex;align-items:center;gap:10px;min-width:0}.mg-topbar b{font-size:17px;white-space:nowrap}.mg-topbar small{font-size:13px;color:#6e809b}
.mg-topmark{display:inline-flex;align-items:center;justify-content:center;background:#e2eafa;border:1px solid #ccdaf2;border-radius:8px;font-size:13px;color:#4568b1;width:26px;height:26px}
.mg-version{font-size:11px;letter-spacing:1.3px;color:#5e7397;background:#e9effa;border:1px solid #d6e1f2;padding:5px 9px;border-radius:7px;white-space:nowrap}
.mg-pane-title{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:13px 18px;border-bottom:1px solid #e2e9f4;background:linear-gradient(105deg,#f1f5ff,#fafcff);min-height:58px;box-sizing:border-box}
.mg-pane-title>span{display:flex;align-items:center;gap:10px;min-width:0}.mg-pane-title b{font-size:15px;white-space:nowrap;color:#294872}.mg-pane-title small{font-size:12px;color:#7586a0}.mg-pane-title em{font-size:11px;font-style:normal;color:#3465bf;background:#e4ecff;padding:4px 7px;border-radius:6px;white-space:nowrap}
.mg-monitor-title{background:linear-gradient(105deg,#edf8f7,#fcfefe)}.mg-monitor-title b{color:#247774}.mg-monitor-title em{background:#e0f2ef;color:#247774}
.mg-results-title{background:linear-gradient(105deg,#fdf5e6,#fffdf8)}.mg-results-title b{color:#956a27}.mg-results-title em{background:#f7ecd5;color:#956a27}
.mg-hero{padding:40px 5px 26px;text-align:center}.mg-eyebrow{font-size:12px;font-weight:600;letter-spacing:2px;color:#34898f;margin-bottom:16px}.mg-hero h1{font-size:28px!important;color:#213c67;letter-spacing:-.5px}.mg-hero p{font-size:15px;color:#75859d;line-height:1.9}.mg-example-label{font-size:13px;color:#798ba4;margin:14px 0 10px}
.mg-pill{display:inline-block;background:#edf4fc;border:1px solid #dce7f7;border-radius:8px;padding:4px 8px;margin:3px;font-size:13px;color:#345f96}
*{scrollbar-width:thin;scrollbar-color:#c2cee0 transparent}
@media(max-width:1250px){.mg-topbar small,.mg-pane-title small{display:none}[data-testid=stMainBlockContainer]{padding-left:12px!important;padding-right:12px!important}.st-key-mg_transcript,.st-key-mg_monitor,.st-key-mg_results{padding:12px!important}.mg-pane-title{padding:11px 13px}}
@media(prefers-reduced-motion:reduce){*{transition:none!important;scroll-behavior:auto!important}}

/* v11: a single stretch column in every grid, not implicit content columns.
   Streamlit computes child widths from its FlexContext; override those widths
   at Grid boundaries as well as the outer wrapper to prevent the v10 half-width UI. */
.st-key-mg_chat_pane[data-testid=stVerticalBlock],.st-key-mg_chat_pane>[data-testid=stVerticalBlock],.st-key-mg_drawer[data-testid=stVerticalBlock],.st-key-mg_drawer>[data-testid=stVerticalBlock]{grid-template-columns:minmax(0,1fr)!important;justify-items:stretch!important;align-items:stretch!important}
.st-key-mg_chat_pane>*,.st-key-mg_chat_pane>[data-testid=stVerticalBlock]>*,.st-key-mg_drawer>*,.st-key-mg_drawer>[data-testid=stVerticalBlock]>*{width:100%!important;max-width:100%!important;min-width:0!important;justify-self:stretch!important;box-sizing:border-box}
.st-key-mg_transcript,.st-key-mg_composer,.st-key-mg_composer>*,.st-key-mg_composer [data-testid=stChatInput],.st-key-mg_chat_pane .mg-pane-title{width:100%!important;max-width:100%!important;min-width:0!important;box-sizing:border-box}
.st-key-mg_transcript>[data-testid=stElementContainer],.st-key-mg_transcript>[data-testid=stLayoutWrapper]{width:100%!important;min-width:0!important;max-width:100%!important}
[data-testid=stLayoutWrapper]:has(>.st-key-mg_drawer),[data-testid=stLayoutWrapper]:has(>.st-key-mg_drawer_body),[data-testid=stLayoutWrapper]:has(>.st-key-mg_rail){height:100%!important;min-height:0!important;max-height:100%;overflow:hidden!important;flex:1 1 0!important;width:100%!important}
.st-key-mg_workspace [data-testid=stColumn]>[data-testid=stVerticalBlock]:has(.st-key-mg_drawer),.st-key-mg_workspace [data-testid=stColumn]>[data-testid=stVerticalBlock]:has(.st-key-mg_rail){height:100%!important;min-height:0;gap:0}
.st-key-mg_drawer{height:100%!important;min-height:0!important;max-height:100%;padding:0!important;margin:0!important;overflow:hidden!important;background:#fff;border:1px solid #dce6ed;border-radius:18px;box-shadow:0 4px 20px #36567807}
.st-key-mg_drawer[data-testid=stVerticalBlock],.st-key-mg_drawer>[data-testid=stVerticalBlock]{display:grid!important;grid-template-rows:auto minmax(0,1fr);gap:0!important;height:100%;min-height:0}
[data-testid=stLayoutWrapper]:has(>.st-key-mg_drawer_header){height:auto!important;flex:0 0 auto!important;width:100%!important}
.st-key-mg_drawer_header{padding:14px!important;margin:0!important;border-bottom:1px solid #e1e9f0;background:linear-gradient(110deg,#f0f6f9,#fafcfe);width:100%!important}
.mg-drawer-heading b{font-size:15px;color:#385670;display:block}.mg-drawer-heading small{font-size:12px;color:#8494a7;display:block;margin-top:4px}
.st-key-mg_drawer_header .stButton button{font-size:12px!important;min-height:36px;background:#fff;border-color:#dbe5ee;padding:4px 6px;white-space:nowrap}
.st-key-mg_drawer_body{height:100%!important;min-height:0!important;max-height:100%;width:100%!important;overflow:auto!important;overscroll-behavior:contain;scrollbar-gutter:stable;box-sizing:border-box;padding:16px!important;margin:0!important;gap:12px!important}
.st-key-mg_drawer_body>[data-testid=stVerticalBlock]{height:auto!important;min-height:0}
.st-key-mg_rail{height:100%!important;min-height:0!important;max-height:100%;width:100%!important;padding:10px 5px!important;margin:0!important;background:#edf3f7;border:1px solid #e0e8ef;border-radius:16px;gap:10px!important;overflow-y:auto!important;overflow-x:hidden!important;align-items:stretch}
.st-key-mg_rail>*{width:100%!important;max-width:100%!important;flex:0 0 auto!important;min-width:0}
.mg-rail-label{text-align:center;font-size:11px;letter-spacing:1px;color:#8c9caf;padding:6px 0 4px}
.mg-rail-note{text-align:center;font-size:11px;line-height:1.8;color:#9aa8b8;margin-top:10px}
.st-key-mg_rail .stButton button{width:100%;min-height:72px;padding:10px 2px;border:1px solid transparent;background:transparent;border-radius:12px;display:flex;flex-direction:column;gap:6px;color:#637e96;box-shadow:none}
.st-key-mg_rail .stButton button p{font-size:12px!important;line-height:1.4!important}
.st-key-mg_rail .stButton button:hover{background:white;border-color:#d4e2ec;color:#357080}
.st-key-mg_rail .stButton button[kind=primary]{color:#307987;background:#e0f0f2;border-color:#c5e1e5;box-shadow:0 2px 7px #367d8b09}
/* Gentle, consistent accents and restrained surface contrast. */
:root{--mg-blue:#427c93;--mg-ink:#30455f;--mg-muted:#7b8c9f;--mg-line:#e0e8f0}
.stButton button[kind=primary],button[data-testid=stBaseButton-primary]{background:#427c93;border-color:#427c93}
[data-testid=stSidebar] .stButton button[kind=primary]{background:#427c93;color:#fff;border-color:#427c93}
.st-key-mg_chat_pane{box-shadow:0 5px 24px #36567806;border-color:#e0e8ef!important}
.mg-pane-title{background:linear-gradient(110deg,#f5f8fc,#fcfdfd);border-color:#e6edf2;min-height:60px}.mg-pane-title b{color:#3d5c77}.mg-pane-title em{color:#538a93;background:#e9f3f4}
.mg-topbar{color:#3a526c}.mg-topbar b{font-weight:600}.mg-version{color:#8395a8;background:#f2f6f9;border-color:#e2eaf1;letter-spacing:.8px}
.st-key-mg_composer{background:#f8fafc;border-color:#e3ebf2;padding:14px 18px!important}
.st-key-mg_composer [data-testid=stChatInput]{border-color:#d9e5ee;box-shadow:0 3px 14px #36567806;padding:8px;border-radius:16px}
[data-testid=stChatMessage]{background:#f0f6fb;border-color:#e0eaf3;border-radius:16px}
[data-testid=stAlert]{background:#f0f6fc;border-color:#e0ebf6}
[data-baseweb=tab][aria-selected=true]{color:#427c93}[data-baseweb=tab-highlight]{background:#427c93}
.mg-hero{padding:20px 8px 24px;text-align:center;width:100%}.mg-hero-logo{width:62px;height:62px;object-fit:contain;margin-bottom:16px;filter:drop-shadow(0 6px 10px #b8a36622)}
.mg-eyebrow{font-size:11px;font-weight:600;letter-spacing:1.6px;color:#7c9ba8;margin-bottom:15px}.mg-hero h1{font-size:29px!important;line-height:1.45;letter-spacing:.2px;color:#35546b;margin:10px 0 18px;font-weight:600}.mg-hero p{font-size:15px;line-height:1.9;color:#8191a3;margin:0}
.mg-workflow{display:flex;align-items:center;justify-content:center;gap:16px;margin:24px 0 0;font-size:12px;color:#8393a5}.mg-workflow span{background:#f3f7fa;padding:6px 10px;border:1px solid #e7edf2;border-radius:8px}.mg-workflow i{font-style:normal;color:#c4ced9}
.st-key-mg_transcript:has(.mg-hero){justify-content:safe center!important}
.st-key-mg_transcript:has(.mg-hero)>*{flex:0 0 auto!important;max-width:960px!important;margin-left:auto!important;margin-right:auto!important;width:100%!important}
.st-key-mg_starter_cards{width:100%!important;padding:0!important}
.st-key-mg_starter_cards .stButton button{width:100%!important;min-height:105px;padding:18px 16px;text-align:left;align-items:flex-start;justify-content:flex-start;white-space:pre-line;background:#fcfdfe;border-color:#dfe8ef;box-shadow:0 3px 10px #36567803;border-radius:14px}
.st-key-mg_starter_cards .stButton button p{font-size:13px!important;line-height:1.9!important;color:#8694a6;white-space:pre-line}
.st-key-mg_starter_cards .stButton button strong{font-size:15px;color:#526e86;line-height:2}
.st-key-mg_starter_cards .stButton button:hover{background:#f0f7fa;border-color:#bcd3dd}
.mg-welcome-note{font-size:13px;line-height:1.8;text-align:center;color:#9aa7b6;margin-top:10px;margin-bottom:12px}
@media(max-width:1100px){.mg-topbar small,.mg-pane-title small{display:none}.mg-hero h1{font-size:25px!important}.mg-workflow{gap:6px}.mg-workflow span{padding:5px 7px}.st-key-mg_starter_cards .stButton button{padding:12px 10px}}
@media(max-width:800px){.mg-version{display:none}.st-key-mg_workspace{overflow-x:auto!important}.mg-topbar b{font-size:15px}.mg-workflow{flex-wrap:wrap}.st-key-mg_transcript{padding:12px!important}.mg-hero h1{font-size:23px!important}.mg-hero-logo{width:48px;height:48px}}
.st-key-mg_workspace>[data-testid=stHorizontalBlock]>[data-testid=stColumn]:has(.st-key-mg_rail){flex:0 0 66px!important;width:66px!important;min-width:66px!important;max-width:66px!important}
.st-key-mg_workspace>[data-testid=stHorizontalBlock]>[data-testid=stColumn]:has(.st-key-mg_drawer){flex:0 0 clamp(320px,31vw,500px)!important;width:clamp(320px,31vw,500px)!important;min-width:320px!important}
.st-key-mg_workspace>[data-testid=stHorizontalBlock]>[data-testid=stColumn]:has(.st-key-mg_chat_pane),.st-key-mg_workspace>[data-testid=stHorizontalBlock]>[data-testid=stColumn]:has(.st-key-mg_api_pane){flex:1 1 0!important;width:auto!important;min-width:0!important}
@media(max-width:1100px){.st-key-mg_workspace>[data-testid=stHorizontalBlock]:has(.st-key-mg_drawer){min-width:740px!important}}
.st-key-mg_workspace>[data-testid=stLayoutWrapper]>[data-testid=stHorizontalBlock]>[data-testid=stColumn]:has(.st-key-mg_rail){flex:0 0 66px!important;width:66px!important;min-width:66px!important;max-width:66px!important}
.st-key-mg_workspace>[data-testid=stLayoutWrapper]>[data-testid=stHorizontalBlock]>[data-testid=stColumn]:has(.st-key-mg_drawer){flex:0 0 clamp(320px,31vw,500px)!important;width:clamp(320px,31vw,500px)!important;min-width:320px!important}
.st-key-mg_workspace>[data-testid=stLayoutWrapper]>[data-testid=stHorizontalBlock]>[data-testid=stColumn]:has(.st-key-mg_chat_pane),.st-key-mg_workspace>[data-testid=stLayoutWrapper]>[data-testid=stHorizontalBlock]>[data-testid=stColumn]:has(.st-key-mg_api_pane){flex:1 1 0!important;width:auto!important;min-width:0!important}
@media(max-width:1100px){.st-key-mg_workspace>[data-testid=stLayoutWrapper]>[data-testid=stHorizontalBlock]:has(.st-key-mg_drawer){min-width:740px!important}}
[data-testid=stChatInputFileUploadButton] svg{display:none}
[data-testid=stChatInputFileUploadButton]::after{content:'📎';font-size:20px;line-height:1}
/* v12 readable Chinese typography, clearer assistant text and muted labels. */
:root{--mg-ink:#334155;--mg-muted:#64748b}
.stApp,input,textarea,button{font-family:"Noto Sans SC","PingFang SC","Microsoft YaHei",system-ui,sans-serif!important}
.stApp,[data-testid=stMarkdownContainer] p,[data-testid=stMarkdownContainer] li{font-size:16px;line-height:1.85;color:#334155}
[data-testid=stCaptionContainer] p{font-size:14px!important;line-height:1.75!important;color:#718096!important}
[data-testid=stChatMessage]{background:#fff!important;border-color:#e2e9f0!important;padding:20px!important;box-shadow:0 2px 8px #36567803}
[data-testid=stChatMessage] [data-testid=stMarkdownContainer] p,[data-testid=stChatMessage] [data-testid=stMarkdownContainer] li{font-size:16px!important;line-height:1.9!important}
[data-testid=stMarkdownContainer] table{font-size:14.5px;line-height:1.75}
[data-testid=stMarkdownContainer] h1{font-size:27px!important}[data-testid=stMarkdownContainer] h2{font-size:23px!important}[data-testid=stMarkdownContainer] h3{font-size:20px!important}
.stButton button p,.stDownloadButton button p,[data-testid=stWidgetLabel] p{font-size:14px!important;color:inherit}
.st-key-mg_composer textarea{font-size:16px!important;line-height:1.7!important}
.mg-drawer-heading b,.mg-pane-title b{font-size:16px}.mg-drawer-heading small,.mg-pane-title small{font-size:13px}

.st-key-mg_chat_header{gap:0!important;padding:0!important;margin:0!important;width:100%!important}
.st-key-mg_chat_header>*{width:100%!important;min-width:0!important;max-width:100%!important}
.st-key-mg_chat_header [data-testid=stExpander]{max-height:150px;overflow:auto;border-radius:0;border-width:0 0 1px}
.mg-activity{display:flex;align-items:center;gap:10px;padding:10px 16px;background:#eef7f8;border-bottom:1px solid #deebed;color:#386c7c;font-size:14px;line-height:1.6}
.mg-activity>span{display:inline-block;font-size:22px;flex:none}.mg-activity small{display:block;color:#738795;font-size:12px}
.mg-activity-spin{animation:mg-activity-rotate 1s linear infinite}
@keyframes mg-activity-rotate{to{transform:rotate(360deg)}}
</style>'''
