// Aushadhi Relay console: no framework, no build step. Every string from the server is
// inserted as a text node, never parsed as markup, so record text cannot inject HTML.
const $ = (s) => document.querySelector(s);
const state = {
  token: sessionStorage.getItem("token"), user: null, lang: localStorage.getItem("lang") || "en",
  tab: "inbox", caseId: null, facilities: {}, medicines: {}, timer: null, health: null,
  view: localStorage.getItem("view") || "list", filter: "all", casesCache: [],
  caseTab: "summary", sig: "", chatCase: null,
};

// ---------------------------------------------------------------- tiny DOM helpers
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "hidden" || k === "disabled" || k === "selected" || k === "required" || k === "checked") el[k] = !!v;
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}
const SVGNS = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null && v !== false) el.setAttribute(k, v);
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    method: opts.method || "GET",
    headers: { "Content-Type": "application/json", ...(state.token ? { Authorization: "Bearer " + state.token } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && state.token) { signOut(); throw new Error("Session ended. Please sign in again."); }
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data));
  return data;
}

// ---------------------------------------------------------------- language (interface and content)
const I18N = {
  en: {},
  hi: {
    "AI agents on": "AI एजेंट चालू", "AI agents off": "AI एजेंट बंद",
    "Agents explain and choose among verified options. They cannot approve.": "एजेंट सत्यापित विकल्पों में से समझाते और चुनते हैं। वे मंज़ूरी नहीं दे सकते।",
    "Running on deterministic rules alone.": "केवल निश्चित नियमों पर चल रहा है।",
    "Decision support only. A person with authority approves every transfer.": "केवल निर्णय में सहायता। हर स्थानांतरण को अधिकार प्राप्त व्यक्ति ही मंज़ूर करता है।",
    "Overview": "सारांश", "Inbox": "इनबॉक्स", "All cases": "सभी मामले", "Field Chat": "फ़ील्ड चैट", "Report a shortage": "कमी दर्ज करें",
    "Sign out": "साइन आउट", "Your decision": "आपका निर्णय", "Proposed plan": "प्रस्तावित योजना", "Audit trail": "ऑडिट ट्रेल",
    "Agent activity": "एजेंट गतिविधि", "units needed": "इकाइयाँ चाहिए", "units proposed": "इकाइयाँ प्रस्तावित", "opened": "खुला",
    "must approve": "स्वीकृति आवश्यक", "Waiting for you": "आपकी प्रतीक्षा में", "District overview": "ज़िले का सारांश",
    "waiting for you": "आपकी प्रतीक्षा में", "live cases": "सक्रिय मामले", "cases in total": "कुल मामले", "AI calls": "AI कॉल",
    "Transfer route": "स्थानांतरण मार्ग", "How this was kept safe": "यह कैसे सुरक्षित रखा गया", "AI usage on this case": "इस मामले में AI उपयोग",
    "Options the rules verified": "नियमों से जाँचे गए विकल्प", "Checks run by code": "कोड द्वारा की गई जाँच", "Trade-offs": "समझौते",
    "Stock cover": "स्टॉक कवर", "days of cover left": "दिन का स्टॉक शेष", "days of cover when the case opened": "दिन का स्टॉक था, जब मामला खुला", "Case board": "केस बोर्ड", "List": "सूची", "Board": "बोर्ड",
    "Needs a person": "व्यक्ति की ज़रूरत", "In progress": "प्रगति में", "Done": "पूर्ण", "Search or jump to": "खोजें या जाएँ",
    "Sign in": "साइन इन करें", "Continue with Google": "Google से जारी रखें", "or choose a demo role": "या डेमो भूमिका चुनें", "district": "ज़िला",
    "Use the Google account your district officer added. What you may do is set by your administrator.": "वही Google खाता उपयोग करें जो आपके ज़िला अधिकारी ने जोड़ा है। आप क्या कर सकते हैं, यह आपका प्रशासक तय करता है।",
    "Demo only: all people, facilities and stock here are invented.": "केवल डेमो: यहाँ सभी लोग, सुविधाएँ और स्टॉक काल्पनिक हैं।",
    "Watches stock across a district's public health facilities, works out why a shortage is happening and proposes a transfer plan. An officer with the right authority approves every transfer.": "ज़िले की सरकारी स्वास्थ्य सुविधाओं में स्टॉक पर नज़र रखता है, कमी का कारण खोजता है और स्थानांतरण योजना सुझाता है। हर स्थानांतरण को उचित अधिकार वाला अधिकारी स्वीकृत करता है।",
    "AI proposes": "AI सुझाता है", "Code verifies": "कोड जाँचता है", "A person approves": "इंसान स्वीकृत करता है",
    "Agents investigate the cause and choose among options the rules already verified.": "एजेंट कारण की जाँच करते हैं और नियमों से पहले जाँचे गए विकल्पों में से चुनते हैं।",
    "Quantities, expiry, eligibility and approver rules come from deterministic code.": "मात्रा, एक्सपायरी, पात्रता और स्वीकृति के नियम निश्चित कोड से तय होते हैं।",
    "Nothing moves until a named person approves. Agents cannot approve, dispatch or close.": "जब तक कोई नामित व्यक्ति स्वीकृत नहीं करता, कुछ नहीं चलता। एजेंट स्वीकृत, रवाना या बंद नहीं कर सकते।",
    "Sign-in is not configured.": "साइन-इन कॉन्फ़िगर नहीं है।",
    "Final step": "अंतिम चरण", "Go back": "वापस जाएँ", "The AI proposed this and code checked it. The decision, and the record of who made it, is yours.": "AI ने यह सुझाया और कोड ने जाँचा। निर्णय, और किसने लिया इसका रिकॉर्ड, आपका है।",
    "Urgency": "तात्कालिकता", "Medicine and place": "दवा और स्थान", "Days of cover": "स्टॉक के दिन", "Need": "ज़रूरत", "Your turn": "आपकी बारी", "Overdue": "देरी से", "All": "सभी",
    "days": "दिन", "of": "में से", "min": "मिनट", "h": "घंटे", "d": "दिन", "due in {n}": "{n} में देय", "{n} past deadline": "समय सीमा से {n} देरी", "target": "लक्ष्य", "days of cover left": "दिन का स्टॉक शेष",
    "case needs your decision.": "मामले को आपके निर्णय की ज़रूरत है।", "cases need your decision.": "मामलों को आपके निर्णय की ज़रूरत है।", "Sorted by urgency, then deadline.": "तात्कालिकता, फिर समय सीमा के अनुसार क्रमबद्ध।",
    "case": "मामला", "cases": "मामले", "Filter cases": "मामले छाँटें", "View": "दृश्य", "No cases match this filter.": "इस छनन से कोई मामला नहीं मिला।", "You are all caught up.": "सब कुछ निपट चुका है।",
    "A person decided, and the record names them.": "एक व्यक्ति ने निर्णय लिया, और रिकॉर्ड में उनका नाम है।",
    "A person with authority still has to decide.": "अधिकार वाले व्यक्ति को अभी निर्णय लेना है।",
    "AI chose this": "AI ने यह चुना",
    "AI proposed": "AI ने सुझाया",
    "AI proposed. It cannot approve, dispatch or close.": "AI ने सुझाया। वह स्वीकृत, रवाना या बंद नहीं कर सकता।",
    "AI was unavailable; this is the rules' own summary.": "AI उपलब्ध नहीं था; यह नियमों का अपना सारांश है।",
    "Approved by": "स्वीकृत किया:",
    "Approver": "स्वीकृतिकर्ता",
    "Approver chosen by rule": "स्वीकृतिकर्ता नियम से चुना गया:",
    "Approver rule": "स्वीकृति नियम",
    "Approving starts dispatch. Rejecting returns the case to the planner.": "स्वीकृति देने पर रवानगी शुरू होती है। अस्वीकार करने पर मामला योजनाकार के पास लौटता है।",
    "Automatic step": "स्वचालित चरण",
    "Batch": "बैच",
    "Cannot approve.": "स्वीकृत नहीं कर सकता।",
    "Check failed": "जाँच विफल",
    "Check it against the verified plan below": "इसे नीचे की जाँची हुई योजना से मिलाएँ",
    "Code computed every quantity and eligibility.": "हर मात्रा और पात्रता कोड ने निकाली।",
    "Code verified": "कोड ने जाँचा",
    "Critical: under 3 days": "गंभीर: 3 दिन से कम",
    "Decision": "निर्णय",
    "Decisions are recorded under your name.": "निर्णय आपके नाम से दर्ज होते हैं।",
    "District officer": "ज़िला अधिकारी",
    "Due": "समय सीमा",
    "Enough cover": "पर्याप्त स्टॉक",
    "Every quantity re-computed by a second, independent verifier": "हर मात्रा दूसरे, स्वतंत्र जाँचकर्ता ने दोबारा निकाली",
    "Investigated the cause and chose among verified options.": "कारण की जाँच की और जाँचे हुए विकल्पों में से चुना।",
    "Low: under 7 days": "कम: 7 दिन से कम",
    "Needed": "आवश्यक",
    "No plan yet": "अभी कोई योजना नहीं",
    "Not yet": "अभी नहीं",
    "Nothing moves until a person decides.": "जब तक कोई व्यक्ति निर्णय नहीं लेता, कुछ नहीं चलता।",
    "Only batches that expire after the transfer window": "केवल वे बैच जो स्थानांतरण अवधि के बाद एक्सपायर होते हैं",
    "Quantities, expiry, eligibility and approver rule checked by a second verifier.": "मात्रा, एक्सपायरी, पात्रता और स्वीकृति नियम दूसरे जाँचकर्ता ने जाँचे।",
    "Reason": "कारण",
    "Reason (required for reject, modify, more information, refute, close)": "कारण (अस्वीकार, बदलाव, जानकारी माँगने, खंडन या बंद करने के लिए ज़रूरी)",
    "Reminders have gone out in Field Chat": "फ़ील्ड चैट में अनुस्मारक भेजे जा चुके हैं",
    "Review and approve": "देखें और स्वीकृत करें",
    "Rules proposed": "नियमों ने सुझाया",
    "Rules verified": "नियमों से जाँचा",
    "Run watchdog now": "निगरानी अभी चलाएँ",
    "Safety checks": "सुरक्षा जाँच",
    "Show what the agent read": "देखें एजेंट ने क्या पढ़ा",
    "Source stock does not need a physical check": "स्रोत स्टॉक की भौतिक जाँच की ज़रूरत नहीं",
    "Straight-line distances. Roads are longer.": "सीधी दूरी। सड़क से दूरी अधिक है।",
    "The arrival time is estimated from distance; the case is flagged if the load is late.": "पहुँचने का समय दूरी से आँका गया है; माल देर से पहुँचा तो मामला चिह्नित होगा।",
    "The deterministic rules proposed the plan.": "निश्चित नियमों ने योजना सुझाई।",
    "The independent check failed.": "स्वतंत्र जाँच विफल रही।",
    "The system never decides in someone's place.": "सिस्टम किसी की जगह निर्णय नहीं लेता।",
    "This case is closed.": "यह मामला बंद है।",
    "This case is resolved. Nothing more is needed.": "यह मामला सुलझ गया है। और कुछ नहीं चाहिए।",
    "This case is waiting on an automatic step.": "यह मामला एक स्वचालित चरण की प्रतीक्षा में है।",
    "This reference was read during the run; its text is in the audit trail.": "यह संदर्भ रन के दौरान पढ़ा गया था; इसका पाठ ऑडिट ट्रेल में है।",
    "Transfer plan": "स्थानांतरण योजना",
    "Uses about": "खपत लगभग",
    "Vehicle": "वाहन",
    "Vehicle or driver (optional)": "वाहन या चालक (वैकल्पिक)",
    "Verified": "जाँचा हुआ",
    "Verify stock physically first at": "पहले स्टॉक की भौतिक जाँच करें:",
    "Who decided what": "किसने क्या तय किया",
    "You can read everything but cannot act.": "आप सब कुछ पढ़ सकते हैं, पर कार्रवाई नहीं कर सकते।",
    "about": "लगभग",
    "and the district officer has been alerted.": "और ज़िला अधिकारी को सूचित किया गया है।",
    "approved by": "स्वीकृत:",
    "events, append-only": "घटनाएँ, केवल जोड़ी जा सकती हैं",
    "expires": "एक्सपायरी",
    "for": "के लिए",
    "leg": "चरण",
    "legs": "चरण",
    "on time": "समय पर",
    "past deadline": "समय सीमा पार",
    "reminder": "अनुस्मारक",
    "straight line": "सीधी दूरी",
    "the rules' default": "नियमों का डिफ़ॉल्ट",
    "units": "इकाइयाँ",
    "units a day": "इकाइयाँ प्रतिदिन",
    "you": "आप",
    "Show details": "विवरण दिखाएँ",
    "Cases by stage": "चरण के अनुसार मामले",
    "District map": "ज़िले का नक्शा",
    "Every waiting case has a named person and a deadline. When one passes, that person is reminded in Field Chat, then the district officer is alerted. It also re-checks approved plans against fresh stock. It never approves, dispatches or closes anything.": "हर प्रतीक्षारत मामले में एक नामित व्यक्ति और समय सीमा होती है। समय सीमा बीतने पर उस व्यक्ति को फ़ील्ड चैट में याद दिलाया जाता है, फिर ज़िला अधिकारी को सूचित किया जाता है। यह स्वीकृत योजनाओं को ताज़ा स्टॉक से भी दोबारा जाँचता है। यह कभी स्वीकृत, रवाना या बंद नहीं करता।",
    "How a decision is made": "निर्णय कैसे होता है",
    "Live cases by urgency": "तात्कालिकता के अनुसार सक्रिय मामले",
    "Lowest days of cover": "सबसे कम स्टॉक के दिन",
    "Needs you now": "अभी आपकी ज़रूरत",
    "No cases yet.": "अभी कोई मामला नहीं।",
    "Open and decide": "खोलें और निर्णय लें",
    "Select a pulsing facility to open its case": "मामला खोलने के लिए चमकती सुविधा चुनें",
    "Three agents work inside a bounded loop: an investigator reads the records and field notes, a planner chooses among options the rules already verified, and a communicator drafts a bilingual briefing. If an agent fails, the rules take over and it is logged.": "तीन एजेंट सीमित दायरे में काम करते हैं: जाँचकर्ता रिकॉर्ड और फ़ील्ड नोट पढ़ता है, योजनाकार नियमों से जाँचे विकल्पों में से चुनता है, और संचारक द्विभाषी सारांश लिखता है। कोई एजेंट विफल हो तो नियम काम सँभालते हैं और यह दर्ज होता है।",
    "Watchdog": "निगरानी",
    "What needs a person, and what the AI has been doing.": "किसे व्यक्ति की ज़रूरत है, और AI क्या करता रहा है।",
    "decision": "निर्णय",
    "decisions": "निर्णय",
    "never decides": "कभी निर्णय नहीं लेता",
    "replayed": "दोबारा चलाए गए",
    "Idle": "निष्क्रिय",
    "Waiting": "प्रतीक्षा में",
    "Investigates and chooses among verified options.": "जाँच करता है और जाँचे हुए विकल्पों में से चुनता है।",
    "Quantities, expiry, eligibility and approver.": "मात्रा, एक्सपायरी, पात्रता और स्वीकृतिकर्ता।",
    "Agents cannot approve, dispatch or close.": "एजेंट स्वीकृत, रवाना या बंद नहीं कर सकते।",
    "Choose a demo role": "डेमो भूमिका चुनें", "Check and open case": "जाँचें और मामला खोलें", "Facility": "सुविधा", "Medicine": "दवा",
    "Replay agent run": "एजेंट रन दोबारा देखें", "Confirm": "पुष्टि करें", "Cancel": "रद्द करें", "Back": "वापस",
    "AI briefing": "AI सारांश", "Standard summary": "मानक सारांश", "Report a shortage ": "कमी दर्ज करें",
    "I have read the plan and I decide": "मैंने योजना पढ़ ली है और निर्णय मेरा है", "Nothing needs your action right now.": "अभी आपकी कोई कार्रवाई लंबित नहीं है।",
    "Detected": "पहचान", "Investigate": "जाँच", "Sources": "स्रोत", "Plan": "योजना", "Approval": "स्वीकृति", "Dispatch": "रवानगी",
    "In transit": "रास्ते में", "Received": "प्राप्त", "Resolved": "समाधान", "synthetic data": "कृत्रिम डेटा",
    "By facility": "सुविधा के अनुसार", "By medicine": "दवा के अनुसार", "Causes found": "पाए गए कारण", "No data in this window.": "इस अवधि में कोई डेटा नहीं।", "Print": "प्रिंट",
    "Where shortages keep coming back, and how the district handled them. Counts and medians of recorded events; nothing is estimated.": "कहाँ बार-बार कमी आती है और ज़िले ने उसे कैसे संभाला। दर्ज घटनाओं की गिनती और माध्यिका; कुछ भी अनुमानित नहीं।",
    "to": "से",
    "Critical": "गंभीर", "High": "उच्च", "Medium": "मध्यम", "Low": "कम", "Needs verification": "जाँच आवश्यक", "Triaged": "प्राथमिकता तय", "Investigating": "जाँच जारी", "Sourcing": "स्रोत खोज", "Awaiting approval": "स्वीकृति की प्रतीक्षा", "Approved": "स्वीकृत", "Replanning": "नई योजना", "Dispatched": "रवाना", "Reconciled": "मिलान हुआ", "Closed unresolved": "बिना समाधान बंद", "Closed not a shortage": "कमी नहीं, बंद", "Open Reports to see how the district is doing, or report another shortage.": "ज़िले की स्थिति देखने के लिए रिपोर्ट खोलें, या एक और कमी दर्ज करें।", "Read the plan, then decide.": "योजना पढ़ें, फिर निर्णय लें।", "It is your turn": "अब आपकी बारी है", "Switch to that person to carry the case on.": "मामले को आगे बढ़ाने के लिए उस व्यक्ति के रूप में प्रवेश करें।", "This step belongs to someone without a demo login.": "यह चरण ऐसे व्यक्ति का है जिसका डेमो लॉगिन नहीं है।", "The system is working on this case. It will move on by itself in a moment.": "सिस्टम इस मामले पर काम कर रहा है। कुछ ही देर में यह अपने-आप आगे बढ़ेगा।",
    "the facility to count its shelf and confirm the shortage": "सुविधा द्वारा शेल्फ़ गिनकर कमी की पुष्टि", "an approver to decide on the plan": "योजना पर निर्णय के लिए स्वीकृतिकर्ता", "the source to hand the stock over for dispatch": "स्रोत द्वारा रवानगी के लिए स्टॉक सौंपना", "the source to confirm the vehicle has left": "स्रोत द्वारा वाहन रवाना होने की पुष्टि", "the recipient to confirm what arrived (the load is past its ETA)": "प्राप्तकर्ता द्वारा पहुँचे माल की पुष्टि (माल अनुमानित समय से लेट है)", "the district officer to decide the next step": "अगला कदम तय करने के लिए ज़िला अधिकारी", "the district officer to accept or reject a receipt that did not match the plan": "योजना से न मिलने वाली प्राप्ति को स्वीकारने या अस्वीकारने के लिए ज़िला अधिकारी",
    "warehouse": "गोदाम", "proposed route": "प्रस्तावित मार्ग", "Store manager": "स्टोर प्रबंधक", "Facility in-charge": "सुविधा प्रभारी", "Chc medical officer": "सीएचसी चिकित्सा अधिकारी", "CHC medical officer": "सीएचसी चिकित्सा अधिकारी",
    "Availability": "उपलब्धता", "Reports": "रिपोर्ट", "Waiting on": "प्रतीक्षा में", "overdue": "देरी", "Guided demo": "निर्देशित डेमो",
    "Welcome back": "स्वागत है", "To": "प्राप्तकर्ता:", "no longer applies": "अब लागू नहीं", "Conversations": "बातचीत", "Earlier updates": "पुराने संदेश", "Reply needed": "जवाब चाहिए", "Summary": "सारांश", "Plan and route": "योजना और मार्ग", "History": "इतिहास", "Next step": "अगला कदम",
    "See the full plan": "पूरी योजना देखें", "View case": "मामला देखें", "Sections of this case": "इस मामले के भाग",
    "Verify": "जाँच", "Work": "काम", "Insight": "जानकारी", "Admin": "प्रशासन", "Access": "पहुँच", "Approve": "स्वीकृति", "Move stock": "स्टॉक भेजना", "Escalated": "बढ़ाया गया", "Planning": "योजना बन रही है",
  },
};
const ACTION_HI = {
  approve: "स्वीकृत करें", reject: "अस्वीकार करें", modify: "बदलें", request_info: "और जानकारी माँगें", confirm_dispatch: "रवानगी की पुष्टि",
  mark_in_transit: "रास्ते में चिह्नित करें", confirm_receipt: "प्राप्ति की पुष्टि", facility_confirms: "सुविधा पुष्टि करती है",
  facility_refutes: "सुविधा असहमत है", source_stock_invalid: "स्रोत स्टॉक अमान्य", transit_failed: "ढुलाई विफल", authorise_closure: "बंद करने की अनुमति", transport_unavailable: "गाड़ी उपलब्ध नहीं", new_option: "नए विकल्प खोजें",
  accept_discrepancy: "डिलीवरी स्वीकार करें", reject_receipt: "डिलीवरी अस्वीकार करें",
};
const ACTION_EN = { accept_discrepancy: "Accept the delivery", reject_receipt: "Reject the delivery", new_option: "Look for new options", transit_failed: "Report as lost", transport_unavailable: "Transport unavailable", confirm_dispatch: "Confirm dispatch" };
const t = (k) => (state.lang === "hi" && I18N.hi[k]) || k;
// Digit grouping the way the district reads it (1,32,600), never a bare 132600.
const nf = (v) => (v == null ? "—" : Number(v).toLocaleString(state.lang === "hi" ? "hi-IN" : "en-IN"));
const human = (x) => String(x || "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())
  .replace(/\bChc\b/g, "CHC").replace(/\bPhc\b/g, "PHC").replace(/\bIncharge\b/g, "in-charge");
const actionLabel = (a) => (state.lang === "hi" && ACTION_HI[a]) || ACTION_EN[a] || human(a);
// Facility names read like places. The generator numbers them ("CHC Sample-4", "PHC Sample-4.3");
// the console shows block and village names instead. Display only: ids, evidence and the audit
// trail keep the generator's names.
const BLOCKS = ["Rampur", "Shivpur", "Bhagwanpur", "Kanhaura", "Devnagar"];
const VILLAGES = ["Madhopur", "Alipur", "Sarai Mir", "Gopalpur", "Nauranga", "Bhitari", "Kotwa", "Hasanpur", "Lalganj Khas", "Jamuni",
  "Pipra", "Aurangabad Kalan", "Tikri", "Sultanpur Dih", "Bargaon", "Chandpur", "Kheri Mafi", "Raipur Gadi", "Mohanpur", "Salempur",
  "Dhaurahra", "Nandgaon", "Phulpur Khurd", "Bairiya", "Kunda Jagir"];
const placeName = (text) => String(text ?? "").replace(/ \(synthetic\)/g, "")
  .replace(/Sampleganj District Medical Store/g, "District Medical Store")
  .replace(/\bCHC Sample-(\d+)\b/g, (_, c) => "CHC " + (BLOCKS[(+c - 1) % BLOCKS.length]))
  .replace(/\bPHC Sample-(\d+)\.(\d+)\b/g, (_, c, p) => "PHC " + VILLAGES[((+c - 1) * 5 + (+p - 1)) % VILLAGES.length]);
const fname = (id) => (state.facilities[id] ? placeName(state.facilities[id].name) : id);
const mname = (id) => (state.medicines[id] ? state.medicines[id].name : id);
// Prose for people: facility ids become names. Evidence references are never passed through this.
const pretty = (text) => placeName(text)
  .replace(/(?<![\w:-])(?:phc|chc|wh)-\d+(?:-\d+)?(?![\w:-])/g, (id) => fname(id));
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const day = (iso) => { const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(String(iso)); return m ? `${+m[3]} ${MONTHS[m[2] - 1]} ${m[1]}` : String(iso); };
const when = (iso) => `${day(iso)}, ${String(iso).slice(11, 16)} UTC`;
const ago = (iso) => {
  const ms = Date.now() - Date.parse(iso);
  if (!Number.isFinite(ms) || ms < 0 || ms > 3 * 365 * 864e5) return when(iso); // the synthetic clock may differ
  const m = Math.round(ms / 6e4);
  return m < 60 ? m + " min ago" : m < 1440 ? Math.round(m / 60) + " h ago" : Math.round(m / 1440) + " d ago";
};
// Status is never colour alone: urgency is glyph + word + colour; other tones carry an icon or a word.
const URGENCY = ["critical", "high", "medium", "low"];
function badge(tone, ...kids) {
  const lead = URGENCY.includes(tone) ? glyph(tone) : tone === "overdue" ? icon("clock", 13) : tone === "ok" || tone === "verified" ? icon("check", 13)
    : tone === "ai" ? icon("spark", 13) : tone === "human" ? icon("user", 13) : null;
  return h("span", { class: "rl-badge " + tone }, lead, ...kids);
}
const STATE_TONE = { awaiting_approval: "human-soft", resolved: "ok", escalated: "medium", needs_verification: "medium" };
const chip = (text, cls = "") => (URGENCY.includes(cls) ? badge(cls, t(human(text)))
  : h("span", { class: "rl-badge " + (STATE_TONE[cls.replace(/^state-/, "")] || "neutral") }, t(human(text))));
const err = (e) => h("div", { class: "error", role: "alert" }, e.message || String(e));
const usd = (n) => "$" + (n < 0.01 ? n.toFixed(4) : n.toFixed(3));
const pct = (x) => Math.round(x * 100) + "%";
const kmBetween = (a, b) => {
  if (!a || !b || a.latitude == null || b.latitude == null) return null;
  const r = Math.PI / 180, dLat = (b.latitude - a.latitude) * r, dLon = (b.longitude - a.longitude) * r;
  const x = Math.sin(dLat / 2) ** 2 + Math.cos(a.latitude * r) * Math.cos(b.latitude * r) * Math.sin(dLon / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(x));
};

function toast(text) {
  const box = $("#toasts"), el = h("div", { class: "toast" }, text);
  while (box.children.length >= 2) box.firstElementChild.remove();  // never pile up over the page
  box.append(el);
  setTimeout(() => el.remove(), 3200);
}
const skeleton = (n = 3) => h("div", { "aria-busy": "true" }, Array.from({ length: n }, () => h("div", { class: "skeleton" })));
// Line icons from the design: 24 px grid, 1.9 stroke, round caps, currentColor. No emoji.
const ICON = {
  inbox: "M3 13l3-8h12l3 8v6H3z M3 13h5l1.5 2.5h5L16 13h5", list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  plus: "M12 5v14M5 12h14", chat: "M4 5h16v11H9l-5 4z", home: "M4 11l8-7 8 7v9H4z", map: "M9 4l-6 2v14l6-2 6 2 6-2V4l-6 2z M9 4v14 M15 6v14",
  chart: "M4 20V4 M4 20h16 M8 16v-5 M12 16V8 M16 16v-3", shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z", check: "M5 12.5l4.5 4.5L19 7",
  x: "M6 6l12 12M18 6L6 18", spark: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z", clock: "M12 7v5l3 2 M12 3a9 9 0 100 18 9 9 0 000-18z",
  user: "M12 12a4 4 0 100-8 4 4 0 000 8z M4 21c0-4 4-6 8-6s8 2 8 6", arrow: "M5 12h14M13 6l6 6-6 6", search: "M11 4a7 7 0 100 14 7 7 0 000-14z M16.5 16.5L21 21",
  alert: "M12 4l9 16H3z M12 10v4 M12 17h.01", lock: "M6 11h12v9H6z M8 11V8a4 4 0 018 0v3", truck: "M2 6h12v10H2z M14 9h4l3 3v4h-7z M6 19a1.5 1.5 0 100-3 1.5 1.5 0 000 3z M17 19a1.5 1.5 0 100-3 1.5 1.5 0 000 3z",
  chevron: "M9 6l6 6-6 6", code: "M8 7l-5 5 5 5M16 7l5 5-5 5",
};
const icon = (name, size = 18) => s("svg", { class: "rl-icon", viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor", "stroke-width": 1.9, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, s("path", { d: ICON[name] || "" }));
// Urgency is a shape, a word and a colour, never colour alone: diamond critical, triangle high, disc medium, ring low.
const glyph = (level) => s("svg", { class: "rl-icon", viewBox: "0 0 16 16", width: 12, height: 12, "aria-hidden": "true", style: "vertical-align:-1px" },
  level === "critical" ? s("path", { d: "M8 1l7 7-7 7-7-7z", fill: "currentColor" }) : level === "high" ? s("path", { d: "M8 1.5l7 12.5H1z", fill: "currentColor" })
    : level === "medium" ? s("circle", { cx: 8, cy: 8, r: 6, fill: "currentColor" }) : s("circle", { cx: 8, cy: 8, r: 5, fill: "none", stroke: "currentColor", "stroke-width": 2 }));

// ---------------------------------------------------------------- the district map (SVG, from facility coordinates)
function makeProjection(facs, W, H, pad, only = null) {
  const list = Object.values(facs).filter((f) => f.latitude != null && (!only || only.includes(f.id)));
  if (!list.length) return () => ({ x: W / 2, y: H / 2 });
  const lat0 = list.reduce((a, f) => a + f.latitude, 0) / list.length, kx = Math.cos(lat0 * Math.PI / 180);
  const xs = list.map((f) => f.longitude * kx), ys = list.map((f) => -f.latitude);
  const minx = Math.min(...xs), maxx = Math.max(...xs), miny = Math.min(...ys), maxy = Math.max(...ys);
  const sc = Math.min((W - 2 * pad) / (maxx - minx || 1), (H - 2 * pad) / (maxy - miny || 1));
  const ox = (W - (maxx - minx) * sc) / 2, oy = (H - (maxy - miny) * sc) / 2;
  return (f) => ({ x: ox + (f.longitude * kx - minx) * sc, y: oy + (-f.latitude - miny) * sc });
}

// routes: [{from, to, kind: "chosen" | "alt"}]; live: {facilityId: urgency}; focus: ids that get a name label.
function districtMap({ W = 640, H = 360, routes = [], live = {}, focus = [], recipient = null, onPick = null, fit = null }) {
  // `fit` zooms the view to those facilities; everything else is drawn only if it still falls inside.
  const proj = makeProjection(state.facilities, W, H, fit ? 70 : 34, fit), pos = {};
  for (const f of Object.values(state.facilities)) if (f.latitude != null) { const q = proj(f); if (!fit || (q.x > 4 && q.x < W - 4 && q.y > 4 && q.y < H - 4)) pos[f.id] = q; }
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "map", role: "img", "aria-label": "Map of the district's facilities" });
  svg.append(s("defs", {},
    ...[["chosen", "var(--ok)"], ["alt", "var(--muted)"]].map(([k, c]) => s("marker", { id: "arrow-" + k, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" }, s("path", { d: "M0 0L10 5L0 10z", fill: c })))));
  for (const f of Object.values(state.facilities)) if (f.parent_id && pos[f.id] && pos[f.parent_id]) svg.append(s("line", { class: "tree", x1: pos[f.id].x, y1: pos[f.id].y, x2: pos[f.parent_id].x, y2: pos[f.parent_id].y }));
  for (const r of routes) {
    if (!pos[r.from] || !pos[r.to]) continue;
    const a = pos[r.from], b = pos[r.to], d = Math.hypot(b.x - a.x, b.y - a.y) || 1, cut = 11;
    svg.append(s("line", { class: "route " + r.kind, x1: a.x + (b.x - a.x) / d * cut, y1: a.y + (b.y - a.y) / d * cut, x2: b.x - (b.x - a.x) / d * (cut + 4), y2: b.y - (b.y - a.y) / d * (cut + 4), "marker-end": `url(#arrow-${r.kind})` }));
  }
  const order = { phc: 0, chc: 1, warehouse: 2 };
  for (const f of Object.values(state.facilities).sort((a, b) => (order[a.type] ?? 0) - (order[b.type] ?? 0))) {
    const p = pos[f.id]; if (!p) continue;
    const urgent = live[f.id], isRec = f.id === recipient, isSrc = routes.some((r) => r.from === f.id && r.kind === "chosen");
    const cls = "node " + f.type + (urgent ? " live " + urgent : "") + (isRec ? " recipient" : "") + (isSrc ? " source" : "");
    const g = s("g", { class: cls, transform: `translate(${p.x.toFixed(1)},${p.y.toFixed(1)})`, tabindex: onPick && urgent ? "0" : null, role: onPick && urgent ? "button" : null, "aria-label": fname(f.id) }, s("title", {}, f.name + (urgent ? ` · ${urgent} urgency` : "")));
    if (urgent || isRec) g.append(s("circle", { class: "pulse", r: 9 }));
    g.append(f.type === "chc" ? s("rect", { x: -5, y: -5, width: 10, height: 10, transform: "rotate(45)" }) : f.type === "phc" ? s("circle", { r: 4.5 }) : s("rect", { x: -7, y: -7, width: 14, height: 14, rx: 3 }));
    if (focus.includes(f.id)) g.append(s("text", { class: "lbl", y: -14, "text-anchor": p.x > W * 0.72 ? "end" : p.x < W * 0.14 ? "start" : "middle" }, fname(f.id)));
    if (onPick && urgent) { g.addEventListener("click", () => onPick(f.id)); g.addEventListener("keydown", (e) => { if (e.key === "Enter") onPick(f.id); }); }
    svg.append(g);
  }
  return h("div", { class: "mapwrap" }, svg, h("div", { class: "legend tiny muted" },
    h("span", {}, h("i", { class: "k wh" }), t("warehouse")), h("span", {}, h("i", { class: "k chc" }), "CHC"), h("span", {}, h("i", { class: "k phc" }), "PHC"),
    routes.some((r) => r.kind === "chosen") ? h("span", {}, h("i", { class: "k line ok" }), t("proposed route")) : null,
    routes.some((r) => r.kind === "alt") ? h("span", {}, h("i", { class: "k line alt" }), "other verified option") : null));
}

// ---------------------------------------------------------------- shell
const initials = (name) => String(name || "?").split(/[,(]/)[0].trim().split(/\s+/).slice(0, 2).map((x) => x[0]).join("").toUpperCase() || "?";
const shortName = (name) => String(name || "").split(/[,(]/)[0].trim();
const pageHead = (title, sub, ...actions) => h("div", { class: "rl-page-head" }, h("div", {}, h("h1", {}, title), sub ? h("p", { class: "rl-muted" }, sub) : null), ...actions);
function renderWho() {
  const w = $("#who");
  w.replaceChildren();
  const lang = h("div", { class: "rl-lang", role: "group", "aria-label": "Language" },
    ...[["en", "EN"], ["hi", "हिं"]].map(([code, label]) =>
      h("button", { type: "button", "aria-pressed": String(state.lang === code), onclick: () => { state.lang = code; localStorage.setItem("lang", code); document.documentElement.lang = code; render(); } }, label)));
  const u = state.user;
  w.append(...(u ? [h("button", { type: "button", class: "rl-btn ghost sm", onclick: openPalette, "aria-label": "Search and jump (Ctrl K)" }, icon("search", 16), h("span", { class: "lbl" }, t("Search or jump to")), h("kbd", {}, "Ctrl K"))] : []),
    lang,
    ...(u ? [h("div", { class: "rl-me", title: u.name }, h("span", { class: "rl-avatar", "aria-hidden": "true" }, initials(u.name)),
      h("div", { class: "meta" }, h("div", { class: "nm" }, shortName(u.name)), h("div", { class: "rol" }, human(u.role) + (u.facility_id ? " · " + fname(u.facility_id) : "")))),
      h("button", { type: "button", class: "rl-btn ghost sm", onclick: signOut }, t("Sign out"))] : []));
}

function renderCrumb(parts) {
  $("#crumb").replaceChildren(...parts.flatMap((p, i) => [...(i ? [h("span", { class: "rl-muted" }, "/")] : []), typeof p === "string" ? h("span", {}, p) : p]));
}

function renderAgentStatus() {
  const a = state.health && state.health.agents;
  const box = $("#agentstatus");
  box.replaceChildren();
  if (!a) return;
  box.append(
    h("span", { class: "rl-badge " + (a.enabled ? "ai" : "low") }, a.enabled ? icon("spark", 13) : null, a.enabled ? t("AI agents on") : t("AI agents off")),
    h("div", { style: "margin-top:6px" }, a.enabled
      ? t("Agents explain and choose among verified options. They cannot approve.")
      : t("Running on deterministic rules alone.")));
}

function signOut() {
  sessionStorage.removeItem("token"); state.token = null; state.user = null; state.caseId = null; state.tab = "inbox";
  state.sig = ""; history.replaceState(null, "", location.pathname); clearInterval(state.timer); render();
}

const TABS = ["inbox", "cases", "overview", "availability", "reports", "chat", "report", "access"];
const route = () => (state.caseId ? "#/case/" + encodeURIComponent(state.caseId) : "#/" + state.tab);
function readRoute() {
  const m = /^#\/(\w+)(?:\/([^/]+))?$/.exec(location.hash);
  if (!m) return false;
  if (m[1] === "case" && m[2]) state.caseId = decodeURIComponent(m[2]);
  else if (TABS.includes(m[1])) { state.tab = m[1]; state.caseId = null; }
  else return false;
  return true;
}
function go(tab, caseId = null) {
  if (caseId !== state.caseId) state.caseTab = "summary";
  state.tab = tab; state.caseId = caseId;
  if (location.hash !== route()) history.pushState(null, "", route());
  window.scrollTo({ top: 0 }); render();
}
window.addEventListener("popstate", () => {
  if (!state.token) return;
  state.caseTab = "summary";
  if (!readRoute()) { state.tab = "inbox"; state.caseId = null; }
  render();
});

function renderTabs(counts = {}) {
  const nav = $("#tabs");
  nav.hidden = !state.user;
  nav.replaceChildren();
  if (!state.user) return;
  const officer = state.user.role === "district_officer" && state.authConfig && state.authConfig.google;
  const groups = [
    ["Work", [["inbox", "Inbox", "inbox"], ["cases", "All cases", "list"], ["report", "Report a shortage", "plus"], ["chat", "Field Chat", "chat"]]],
    ["Insight", [["overview", "Overview", "home"], ["availability", "Availability", "map"], ...(state.user.role === "facility_incharge" ? [] : [["reports", "Reports", "chart"]])]],
    ...(officer ? [["Admin", [["access", "Access", "shield"]]]] : []),
  ];
  for (const [label, tabs] of groups) {
    nav.append(h("div", { class: "rl-label" }, t(label)));
    for (const [id, name, ic] of tabs) {
      nav.append(h("button", { type: "button", "aria-current": state.tab === id && !state.caseId ? "page" : null, onclick: () => go(id) }, icon(ic), h("span", { style: "flex:1" }, t(name)),
        counts[id] ? h("span", { class: "rl-count", "aria-label": `${counts[id]} waiting` }, counts[id]) : null));
    }
  }
  // On a phone the bar scrolls sideways; keep the current page in view.
  nav.querySelector('[aria-current="page"]')?.scrollIntoView?.({ inline: "center", block: "nearest" });
}

// Someone half way through typing must never lose it to a background refresh.
const busy = () => document.hidden || document.querySelector("dialog[open], .running, .running-card")
  || document.activeElement?.matches("input, textarea, select")
  || [...document.querySelectorAll("#app textarea, #app .receipt input, #app .quick input")].some((el) => el.value !== el.defaultValue);
async function snapshot() { return JSON.stringify(await Promise.all([api("/cases"), api("/chat")])); }
async function refresh() {
  if (busy()) return;
  const sig = await snapshot().catch(() => state.sig);
  if (sig !== state.sig && !busy()) render({ quiet: true });
}

async function render({ quiet = false } = {}) {
  clearInterval(state.timer);
  renderWho();
  document.documentElement.lang = state.lang;
  $(".rl-foot span").textContent = t("Decision support only. A person with authority approves every transfer.");
  const app = $("#app");
  app.classList.toggle("enter", !quiet);
  $("#shell").classList.toggle("anon", !state.token);
  try {
    if (!state.health) state.health = await api("/health").catch(() => null);
    renderAgentStatus();
    if (!state.token) { renderCrumb(["Sign in"]); await renderLogin(app); return; }
    if (!state.user) state.user = await api("/auth/me");
    if (!state.authConfig) state.authConfig = await api("/auth/config").catch(() => null);
    if (!Object.keys(state.facilities).length) {
      for (const f of await api("/facilities")) state.facilities[f.id] = f;
      for (const m of await api("/medicines")) state.medicines[m.id] = m;
    }
    renderWho();
    if (state.personas === undefined && state.health && state.health.demo_mode) state.personas = await api("/auth/personas").catch(() => null);
    const [inbox, chat] = await Promise.all([api("/inbox"), api("/chat")]);
    renderTabs({ inbox: inbox.length || 0, chat: chat.filter((m) => m.status === "open").length || 0 });
    if (state.caseId) await renderCase(app, state.caseId);
    else if (state.tab === "overview") await renderOverview(app, inbox);
    else if (state.tab === "inbox") { renderCrumb([t("Inbox")]); renderInbox(app, inbox); }
    else if (state.tab === "cases") { renderCrumb([t("All cases")]); await renderAllCases(app); }
    else if (state.tab === "availability") { renderCrumb([t("Availability")]); await renderAvailability(app); }
    else if (state.tab === "reports") { renderCrumb([t("Reports")]); await renderReports(app); }
    else if (state.tab === "chat") {
      renderCrumb([t("Field Chat")]);
      const cases = await api("/cases");
      if (state.personas === undefined) state.personas = await api("/auth/personas").catch(() => null);
      renderChat(app, chat, cases);
    }
    else if (state.tab === "access") { renderCrumb([t("Access")]); await renderAccess(app); }
    else { renderCrumb([t("Report a shortage")]); renderReport(app); }
    state.sig = await snapshot().catch(() => "");
    clearInterval(state.timer);
    state.timer = setInterval(refresh, 20000);
  } catch (e) { app.replaceChildren(err(e)); }
}

// ---------------------------------------------------------------- sign in
const AUTH_ERRORS = {
  not_granted: "This Google account has not been given access yet. Ask your district officer to add it, then sign in again.",
  google_denied: "Sign-in was cancelled. Nothing was changed.",
  email_unverified: "Google has not verified this email address, so it cannot be used here.",
  flow_missing: "That sign-in did not start in this browser or has expired. Please start again.",
  flow_expired: "That sign-in took too long. Please start again.",
  flow_invalid: "That sign-in could not be checked. Please start again.",
  state_mismatch: "That sign-in could not be checked. Please start again.",
  default: "Google sign-in could not be completed. Please try again; if it keeps happening, tell your administrator.",
};
const googleG = () => s("svg", { viewBox: "0 0 18 18", width: 20, height: 20, "aria-hidden": "true" },
  s("path", { fill: "#4285F4", d: "M17.64 9.2c0-.637-.057-1.251-.164-1.84H9v3.481h4.844a4.14 4.14 0 0 1-1.796 2.716v2.259h2.908c1.702-1.567 2.684-3.875 2.684-6.615z" }),
  s("path", { fill: "#34A853", d: "M9 18c2.43 0 4.467-.806 5.956-2.18l-2.908-2.259c-.806.54-1.837.86-3.048.86-2.344 0-4.328-1.584-5.036-3.711H.957v2.332A8.997 8.997 0 0 0 9 18z" }),
  s("path", { fill: "#FBBC05", d: "M3.964 10.71A5.41 5.41 0 0 1 3.682 9c0-.593.102-1.17.282-1.71V4.958H.957A8.996 8.996 0 0 0 0 9c0 1.452.348 2.827.957 4.042l3.007-2.332z" }),
  s("path", { fill: "#EA4335", d: "M9 3.58c1.321 0 2.508.454 3.44 1.345l2.582-2.58C13.463.891 11.426 0 9 0A8.997 8.997 0 0 0 .957 4.958L3.964 7.29C4.672 5.163 6.656 3.58 9 3.58z" }));

async function renderLogin(app) {
  const cfg = state.authConfig = await api("/auth/config").catch(() => ({ demo: true, google: false, password: false }));
  const personas = cfg.demo ? await api("/auth/personas").catch(() => null) : null;
  const problem = state.authError ? (AUTH_ERRORS[state.authError] || AUTH_ERRORS.default) : null;
  state.authError = null;
  const step = (n, title, body) => h("li", {}, h("span", { class: "n" }, n), h("div", {}, h("b", {}, t(title)), t(body)));
  app.replaceChildren(h("div", { class: "rl-auth" },
    h("section", { class: "rl-auth-brand", "aria-label": "About" },
      h("div", { class: "rl-row" }, h("span", { class: "rl-mark", "aria-hidden": "true" }, icon("plus", 20)), h("b", {}, "Aushadhi Relay")),
      h("h1", {}, state.lang === "hi" ? "दवा की कमी जल्दी पकड़ें, फ़ैसला इंसान का।" : "Medicine shortages, caught early and decided by people."),
      h("p", {}, t("Watches stock across a district's public health facilities, works out why a shortage is happening and proposes a transfer plan. An officer with the right authority approves every transfer.")),
      h("ul", { class: "rl-trust" },
        step("1", "AI proposes", "Agents investigate the cause and choose among options the rules already verified."),
        step("2", "Code verifies", "Quantities, expiry, eligibility and approver rules come from deterministic code."),
        step("3", "A person approves", "Nothing moves until a named person approves. Agents cannot approve, dispatch or close."))),
    h("section", { class: "rl-auth-panel", "aria-label": "Sign in" },
      h("div", {}, h("h2", { class: "rl-serif rl-auth-title" }, t(personas && !cfg.google ? "Choose a demo role" : "Sign in")),
        cfg.google ? h("p", { class: "rl-muted" }, t("Use the Google account your district officer added. What you may do is set by your administrator.")) : null),
      problem ? h("div", { class: "rl-alert", role: "alert" }, problem) : null,
      cfg.google ? h("a", { class: "rl-btn primary lg", href: "/auth/google/start" }, googleG(), t("Continue with Google")) : null,
      cfg.google && (personas || cfg.password) ? h("div", { class: "rl-label rl-center" }, t("or choose a demo role")) : null,
      personas ? h("div", { class: "rl-grid" }, personas.map((p) => h("button", { type: "button", class: "rl-role", onclick: () => signIn(p.id) },
        h("span", { class: "rl-avatar", "aria-hidden": "true" }, initials(p.name)),
        h("span", {}, h("b", {}, shortName(p.name)), h("div", { class: "rl-muted rl-sm" }, human(p.role) + (p.facility_id ? " · " + p.facility_id : " · " + t("district")))),
        icon("chevron", 16)))) : null,
      personas ? h("p", { class: "rl-muted rl-sm" }, t("Demo only: all people, facilities and stock here are invented.")) : null,
      cfg.password && !personas ? passwordForm() : null,
      !cfg.google && !personas && !cfg.password ? h("p", { class: "rl-muted" }, t("Sign-in is not configured.")) : null)));
}
function passwordForm() {
  const id = h("input", { placeholder: "user id", required: true, "aria-label": "User id" }), pw = h("input", { type: "password", placeholder: "password", "aria-label": "Password" });
  return h("form", { class: "row", onsubmit: (e) => { e.preventDefault(); signIn(id.value, pw.value); } }, id, pw, h("button", { class: "rl-btn primary" }, t("Sign in")));
}
async function signIn(userId, password) {
  try {
    const r = await api("/auth/login", { method: "POST", body: { user_id: userId, password } });
    state.token = r.token; sessionStorage.setItem("token", r.token); state.user = r.user; go("inbox");
  } catch (e) { $("#app").prepend(err(e)); }
}

// Google sends the browser back to /ui/#token=... or #auth_error=...; the fragment never reaches a server or a log.
(function takeSignInResult() {
  const frag = new URLSearchParams(location.hash.slice(1));
  if (frag.get("token")) { state.token = frag.get("token"); sessionStorage.setItem("token", state.token); state.tab = "inbox"; }
  if (frag.get("auth_error")) state.authError = frag.get("auth_error");
  if (frag.get("token") || frag.get("auth_error")) history.replaceState(null, "", location.pathname + location.search);
  readRoute();
})();

// ---------------------------------------------------------------- access (district officer, Google sign-in only)
async function renderAccess(app) {
  app.replaceChildren(skeleton(3));
  const grants = await api("/admin/access");
  const ROLES = ["facility_incharge", "chc_medical_officer", "store_manager", "district_officer"];
  const email = h("input", { type: "email", required: true, placeholder: "name@example.org", autocomplete: "off" });
  const name = h("input", { placeholder: "Full name", maxlength: 200 });
  const role = h("select", {}, ROLES.map((r) => h("option", { value: r }, human(r))));
  const fac = h("select", {}, Object.values(state.facilities).sort((x, y) => fname(x.id).localeCompare(fname(y.id))).map((f) => h("option", { value: f.id }, fname(f.id))));
  const sync = () => { fac.disabled = role.value === "district_officer"; };
  role.addEventListener("change", sync); sync();
  const save = async (body, done) => {
    try { await api("/admin/access", { method: "PUT", body }); toast(done); render(); } catch (e) { toast(e.message); }
  };
  const form = h("form", { class: "access-form", onsubmit: (e) => { e.preventDefault(); save({ email: email.value, name: name.value, role: role.value, facility_id: role.value === "district_officer" ? null : fac.value }, "Access saved"); } },
    h("label", {}, "Google email", email), h("label", {}, "Name", name), h("label", {}, "Role", role), h("label", {}, "Facility", fac),
    h("button", { class: "rl-btn primary" }, "Add person"));
  const rows = grants.map((g) => h("tr", { class: g.active ? "" : "off" },
    h("td", {}, h("strong", {}, g.name), h("div", { class: "tiny muted" }, g.email)),
    h("td", {}, h("span", { class: "role-pill" }, human(g.role))),
    h("td", {}, g.facility_id ? fname(g.facility_id) : "District"),
    h("td", { class: "small muted" }, g.last_login_at ? ago(g.last_login_at) : "never"),
    h("td", {}, h("span", { class: "chip " + (g.active ? "state-resolved" : "") }, g.active ? "Active" : "Switched off")),
    h("td", {}, h("button", { class: "rl-btn ghost", onclick: () => save({ email: g.email, name: g.name, role: g.role, facility_id: g.facility_id, active: !g.active }, g.active ? "Access switched off" : "Access restored") }, g.active ? "Switch off" : "Restore"))));
  app.replaceChildren(
    h("h1", {}, "Access"),
    h("p", { class: "muted" }, "Who may sign in with Google, and what each person may do. Approval authority comes from the role you give here, so add people carefully."),
    h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, "Add or change a person")), form,
      h("p", { class: "tiny muted" }, "Saving an email that is already listed changes that person's role. Anyone not listed cannot get in, whatever Google says.")),
    h("div", { class: "rl-panel", style: "overflow-x:auto" }, h("div", { class: "rl-panel-head" }, h("h2", {}, "People with access"), h("span", { class: "tiny muted" }, grants.length + " listed")),
      h("table", {}, h("thead", {}, h("tr", {}, ["Person", "Role", "Facility", "Last sign-in", "Status", ""].map((x) => h("th", {}, x)))), h("tbody", {}, rows))));
}

// ---------------------------------------------------------------- overview
async function renderOverview(app, inbox) {
  renderCrumb([t("Overview")]);
  app.replaceChildren(skeleton(4));
  const [st, all] = await Promise.all([api("/stats"), api("/cases")]);
  const live = {}, isLive = (v) => !TERMINAL.includes(v.case.state);
  for (const v of all) if (isLive(v) && v.case.urgency) live[v.case.recipient_id] = v.case.urgency;
  const liveCases = triageSort(all.filter(isLive)), late = all.filter(isLate).length, now = dataNow(all);
  const tile = (value, label, note, tone = "", noteIcon = null) => h("div", { class: "rl-stat " + tone }, h("div", { class: "v" }, value), h("div", { class: "l" }, label),
    note ? h("div", { class: "d" }, noteIcon ? icon(noteIcon, 14) : null, note) : null);
  const lowest = h("div", { class: "v" }, "…"), lowestNote = h("div", { class: "d" });
  const lowestTile = h("div", { class: "rl-stat" }, lowest, h("div", { class: "l" }, t("Lowest days of cover")), lowestNote);
  Promise.all(liveCases.slice(0, 15).map((v) => getCover(v).then((cv) => (cv ? { v, cv } : null)))).then((rows) => {
    const best = rows.filter(Boolean).sort((x, y) => x.cv.days - y.cv.days)[0];
    lowest.textContent = best ? best.cv.days.toFixed(1) : "—";
    if (best) { lowestTile.classList.toggle("alert", best.cv.days < 3); lowestNote.replaceChildren(best.cv.days < 3 ? icon("alert", 14) : "", fname(best.v.case.recipient_id)); }
  });
  const needs = triageSort(inbox).slice(0, 5);
  const band = inbox.length ? h("section", { class: "rl-needs", "aria-label": t("Needs you now") },
    h("div", { class: "rl-panel-head" }, h("h2", {}, t("Needs you now")), h("span", { class: "rl-badge human" }, icon("user", 13), `${inbox.length} ${t(inbox.length === 1 ? "decision" : "decisions")}`)),
    needs.map((v) => h("div", { class: "rl-need" },
      h("span", { class: "rl-row rl-wrap" }, v.case.urgency ? chip(v.case.urgency, v.case.urgency) : null, overdueChip(v)),
      h("b", { class: "rl-need-name" }, mname(v.case.medicine_id) + " · " + fname(v.case.recipient_id)),
      h("span", { class: "rl-muted rl-sm" }, slaText(v, now)),
      h("button", { type: "button", class: "rl-btn approve sm", onclick: () => go("overview", v.case.case_id) }, t("Open and decide")))),
    inbox.length > needs.length ? h("button", { type: "button", class: "rl-btn ghost sm", onclick: () => go("inbox") }, `${t("All")} ${inbox.length} →`) : null) : null;
  const maxU = Math.max(1, ...Object.values(st.live_by_urgency));
  const bars = URGENCY.map((u) => h("div", { class: "rl-bar" }, badge(u, human(u)),
    h("div", { class: "rl-bar-track", role: "img", "aria-label": `${human(u)}: ${st.live_by_urgency[u] || 0}` }, h("div", { class: "rl-bar-fill " + u, style: `width:${((st.live_by_urgency[u] || 0) / maxU) * 100}%` })),
    h("b", { class: "num" }, String(st.live_by_urgency[u] || 0))));
  const wd = watchdogParts();
  const steps = [["ai", "done", "AI proposes", "Investigates and chooses among verified options."], ["code", "done", "Code verifies", "Quantities, expiry, eligibility and approver."],
    ["human", inbox.length ? "now" : "pending", "A person approves", "Agents cannot approve, dispatch or close."]];
  const STATE = { done: "Done", now: "Waiting", pending: "Idle" }, ICONS = { ai: "spark", code: "check", human: "user" };
  app.replaceChildren(
    pageHead(t("District overview"), t("What needs a person, and what the AI has been doing."), ...(wd.btn ? [wd.btn] : [])),
    ...(band ? [band] : []),
    h("div", { class: "rl-tiles" },
      tile(String(inbox.length), t("waiting for you"), late ? `${late} ${t("overdue")}` : "", inbox.length ? "alert" : "good", late ? "alert" : null),
      tile(String(st.live), t("live cases")),
      lowestTile,
      tile(String(st.ai.calls || 0), t("AI calls"), `${st.ai.replayed || 0} ${t("replayed")} · ${usd(st.ai.cost_usd || 0)}`)),
    h("div", { class: "rl-split" },
      h("div", { class: "rl-stack" },
        h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("District map")), h("span", { class: "rl-sm rl-muted" }, t("Select a pulsing facility to open its case"))),
          districtMap({ live, onPick: (fid) => { const hit = all.find((v) => v.case.recipient_id === fid && v.case.urgency); if (hit) go("cases", hit.case.case_id); } })),
        wd.card),
      h("div", { class: "rl-stack" },
        h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("Live cases by urgency"))), h("div", { class: "rl-bars" }, bars)),
        h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("How a decision is made"))),
          h("ol", { class: "rl-prov", "aria-label": t("How a decision is made") }, steps.map(([actor, stt, title, detail]) => h("li", { class: `${actor} ${stt}` },
            h("span", { class: "dot" }, icon(stt === "done" && actor === "human" ? "check" : ICONS[actor], 16)),
            h("div", {}, h("div", { class: "rl-row rl-spread" }, h("span", { class: "who" }, t(title)), h("span", { class: "state" }, t(STATE[stt]))), h("div", { class: "rl-muted rl-sm" }, t(detail)))))),
          h("p", { class: "rl-sm rl-muted" }, t("Three agents work inside a bounded loop: an investigator reads the records and field notes, a planner chooses among options the rules already verified, and a communicator drafts a bilingual briefing. If an agent fails, the rules take over and it is logged."))),
        h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("Cases by stage"))),
          Object.keys(st.by_state).length ? h("div", { class: "rl-row rl-wrap" }, Object.entries(st.by_state).map(([k, v]) => h("span", { class: "rl-badge " + (STATE_TONE[k] || "neutral") }, `${human(k)} · ${v}`)))
            : h("p", { class: "rl-muted rl-sm" }, t("No cases yet."))))));
}
// The sweep that reminds late people and re-checks approved plans. The button is the officer's; the panel explains and reports.
function watchdogParts() {
  const out = h("div", { "aria-live": "polite" });
  const run = async (btn) => {
    btn.disabled = true;
    try {
      const r = await api("/sweep", { method: "POST" });
      out.replaceChildren(h("div", { class: "notice small" }, `Checked ${r.checked} live case(s): ${r.reminded.length} reminder(s), ${r.invalidated.length} plan(s) re-checked and sent back, ${r.reopened.length} reopened, ${r.errors.length} error(s).`));
    } catch (e) { out.replaceChildren(err(e)); }
    btn.disabled = false;
  };
  const btn = state.user.role === "district_officer" ? h("button", { type: "button", class: "rl-btn", onclick: (e) => run(e.currentTarget) }, icon("spark", 16), t("Run watchdog now")) : null;
  const card = h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("Watchdog")), h("span", { class: "rl-badge neutral" }, t("never decides"))),
    h("p", { class: "rl-sm" }, t("Every waiting case has a named person and a deadline. When one passes, that person is reminded in Field Chat, then the district officer is alerted. It also re-checks approved plans against fresh stock. It never approves, dispatches or closes anything.")), out);
  return { btn, card };
}
// ---------------------------------------------------------------- case list and board
const TERMINAL = ["resolved", "closed_unresolved", "closed_not_a_shortage"];
// The board follows who has to act next. Each column is a state a person can be waiting in.
const BOARD = [["Verify", ["needs_verification"], "human"], ["Approve", ["awaiting_approval"], "human"],
  ["Move stock", ["approved", "dispatched", "in_transit", "received", "reconciled"], "ai"], ["Escalated", ["escalated"], "warn"]];
const overdueChip = (v) => (v.waiting_on && v.waiting_on.overdue ? h("span", { title: "past its deadline; reminders have gone out" }, badge("overdue", t("overdue"))) : null);
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const emptyState = (mark, text, ...actions) => h("div", { class: "rl-panel rl-empty" }, h("div", { class: "big", "aria-hidden": "true" }, icon(mark, 22)), h("p", {}, text), actions.length ? h("div", { class: "row center" }, actions) : null);
const reportButton = () => h("button", { class: "rl-btn primary", onclick: () => go("report") }, t("Report a shortage"));
// ---------------------------------------------------------------- triage table (Inbox and All cases)
const URG_RANK = { critical: 0, high: 1, medium: 2, low: 3 };
const isMine = (v) => v.my_actions.length > 0;
const isLate = (v) => !!(v.waiting_on && v.waiting_on.overdue);
const dueMs = (v) => (v.waiting_on && v.waiting_on.due_at ? Date.parse(v.waiting_on.due_at) : Infinity);
// Most urgent first, then the nearest deadline; finished cases go last.
const triageSort = (items) => [...items].sort((a, b) => (TERMINAL.includes(a.case.state) - TERMINAL.includes(b.case.state))
  || ((URG_RANK[a.case.urgency] ?? 9) - (URG_RANK[b.case.urgency] ?? 9)) || (dueMs(a) - dueMs(b)) || String(a.case.opened_at).localeCompare(String(b.case.opened_at)));

// In demo mode the server runs a fixed simulated clock the browser does not share, so deadlines are measured against the newest data.
function dataNow(items) {
  const newest = Math.max(0, ...items.map((v) => Date.parse(v.case.updated_at) || 0));
  return state.health && state.health.demo_mode && newest && Math.abs(Date.now() - newest) > 30 * 864e5 ? newest : Date.now();
}
const spanText = (ms) => {
  const m = Math.abs(ms) / 6e4;
  return m < 90 ? `${Math.max(1, Math.round(m))} ${t("min")}` : m < 2880 ? `${Math.round(m / 60)} ${t("h")}` : `${Math.round(m / 1440)} ${t("d")}`;
};
function slaText(v, now) {
  const w = v.waiting_on;
  if (!w || !w.due_at) return "";
  const ms = Date.parse(w.due_at) - now;
  if (w.overdue && ms >= 0) return human(t("overdue"));
  return t(ms < 0 ? "{n} past deadline" : "due in {n}").replace("{n}", spanText(ms));
}

const coverCache = new Map();   // "case_id:updated_at" -> {days,target,perDay} | null
const coverQueue = [];
let coverActive = 0;
function miniGauge(cv) {
  const lvl = cv.days < 3 ? "critical" : cv.days < 7 ? "medium" : "ok", pct = Math.max(2, Math.min(100, (cv.days / cv.target) * 100));
  return h("div", { class: "rl-gauge mini " + lvl },
    h("div", { class: "rl-row rl-spread" }, h("b", {}, `${cv.days.toFixed(1)} ${t("days")}`), h("span", { class: "rl-muted rl-sm" }, `${t("of")} ${cv.target}`)),
    h("div", { class: "rl-gauge-bar", style: `--z1:${(3 / cv.target) * 100}%;--z2:${(4 / cv.target) * 100}%`, role: "img", "aria-label": `${cv.days.toFixed(1)} ${t("days of cover left")}, ${t("target")} ${cv.target}` },
      h("i"), h("i"), h("i"), h("div", { class: "rl-gauge-fill", style: `width:${pct}%` }), h("div", { class: "rl-gauge-pin", style: `left:${pct}%` })));
}
// One cached, rate-limited read of a case's opening cover figure; the table and the overview tile both use it.
function getCover(v) {
  const c = v.case, key = c.case_id + ":" + c.updated_at;
  if (coverCache.has(key)) return Promise.resolve(coverCache.get(key));
  return new Promise((resolve) => { coverQueue.push({ key, id: c.case_id, resolve }); setTimeout(pumpCovers, 0); });
}
function pumpCovers() {
  while (coverActive < 4 && coverQueue.length) {
    const job = coverQueue.shift();
    if (coverCache.has(job.key)) { job.resolve(coverCache.get(job.key)); continue; }
    if (job.skip && job.skip()) { job.resolve(null); continue; }
    coverActive++;
    api("/cases/" + job.id).then((full) => { const cv = coverFrom(full.events); coverCache.set(job.key, cv); job.resolve(cv); }, () => job.resolve(null))
      .finally(() => { coverActive--; pumpCovers(); });
  }
}
function loadCover(v, slot) {
  const c = v.case, key = c.case_id + ":" + c.updated_at;
  const paint = (cv) => slot.replaceChildren(cv ? miniGauge(cv) : h("span", { class: "rl-muted" }, "—"));
  if (coverCache.has(key)) { paint(coverCache.get(key)); return; }
  slot.replaceChildren(h("span", { class: "rl-muted rl-sm" }, "…"));
  coverQueue.push({ key, id: c.case_id, resolve: paint, skip: () => !slot.isConnected });   // rows that were left are skipped
  setTimeout(pumpCovers, 0);                                                                 // after the rows are in the page
}

function waitingOn(v) {
  const w = v.waiting_on;
  if (!w) return null;
  const who = personaFor(v.case, w);
  return who ? shortName(who.name) : human(w.role);
}
function triageTable(items, label) {
  const now = dataNow(items);
  const cols = [["Urgency", ""], ["Medicine and place", ""], ["Days of cover", "hide-sm"], ["Need", "hide-md hide-sm"], ["Waiting on", "hide-sm"], ["", ""]];
  const head = h("div", { class: "rl-trow head", "aria-hidden": "true" }, cols.map(([c, cls], i) => h("span", { class: "rl-label " + cls, style: i === 3 ? "text-align:right" : null }, c ? t(c) : "")));
  const rows = triageSort(items).map((v) => {
    const c = v.case, w = v.waiting_on, mine = isMine(v), late = isLate(v), who = waitingOn(v);
    const slot = h("span", { class: "rl-cover" });
    const name = mname(c.medicine_id) + " · " + fname(c.recipient_id);
    const row = h("button", { type: "button", class: "rl-trow", "aria-label": name + " · " + t(human(c.state)) + (mine ? " · " + t("Your turn") : ""), title: mine ? v.my_actions.map(actionLabel).join(", ") : null,
      onclick: () => go(state.tab, c.case_id) },
      h("span", { class: "rl-row rl-urg" }, c.urgency ? chip(c.urgency, c.urgency) : h("span", { class: "rl-muted" }, "—"), late ? badge("overdue", human(t("overdue"))) : null),
      h("span", { class: "rl-cell-med" }, h("div", { class: "t1" }, mname(c.medicine_id)), h("div", { class: "rl-muted rl-sm" }, fname(c.recipient_id) + " · " + human(c.state))),
      h("span", { class: "hide-sm" }, slot),
      h("span", { class: "num hide-md hide-sm" }, c.need_qty ? nf(c.need_qty) : "—"),
      h("span", { class: "rl-sla hide-sm" }, who ? [h("b", { class: late ? "late" : null }, who), h("span", { class: "rl-muted" }, slaText(v, now))] : h("b", { class: "rl-muted" }, "—")),
      h("span", { class: "rl-mark-cell" }, mine ? h("span", { class: "rl-badge human" }, icon("user", 13), t("Your turn")) : icon("chevron", 16)));
    loadCover(v, slot);
    return row;
  });
  return h("div", { class: "rl-table", "aria-label": label }, head, ...rows);
}
function agentsPanel() {
  const a = state.health && state.health.agents;
  if (!a) return null;
  return h("div", { class: "rl-panel rl-agents" }, h("span", { class: "rl-badge " + (a.enabled ? "ai" : "low") }, a.enabled ? icon("spark", 13) : null, a.enabled ? t("AI agents on") : t("AI agents off")),
    h("span", { class: "rl-muted" }, a.enabled ? t("Agents explain and choose among verified options. They cannot approve.") : t("Running on deterministic rules alone.")));
}
function filterSeg(counts, onPick) {
  const seg = h("div", { class: "rl-seg", role: "group", "aria-label": t("Filter cases") });
  const draw = () => seg.replaceChildren(...[["all", "All"], ["mine", "Your turn"], ["overdue", "Overdue"]].map(([k, l]) =>
    h("button", { type: "button", "aria-pressed": String(state.filter === k), onclick: () => { state.filter = k; draw(); onPick(); } }, `${t(l)} ${counts[k]}`)));
  draw();
  return seg;
}
const FILTERS = { all: () => true, mine: isMine, overdue: isLate };

function renderTriagePage(app, { title, sub, items, empty, extra = [] }) {
  const counts = { all: items.length, mine: items.filter(isMine).length, overdue: items.filter(isLate).length };
  const body = h("div", { class: "rl-stack" });
  const draw = () => {
    const shown = items.filter(FILTERS[state.filter] || FILTERS.all);
    body.replaceChildren(...(shown.length ? [triageTable(shown, title), agentsPanel()].filter(Boolean)
      : [items.length ? h("div", { class: "rl-panel rl-muted" }, t("No cases match this filter.")) : emptyState("check", empty, h("button", { class: "rl-btn", onclick: () => go("cases") }, t("All cases")))]));
  };
  draw();
  app.replaceChildren(pageHead(title, sub, h("div", { class: "rl-row rl-wrap" }, ...extra, items.length ? filterSeg(counts, draw) : null)), body);
}
function renderInbox(app, items) {
  const n = items.length;
  renderTriagePage(app, { title: t("Inbox"), items, empty: t("Nothing needs your action right now."),
    sub: n ? `${n} ${t(n === 1 ? "case needs your decision." : "cases need your decision.")} ${t("Sorted by urgency, then deadline.")}` : t("You are all caught up.") });
}

async function renderAllCases(app) {
  const items = await api("/cases");
  state.casesCache = items;
  const n = items.length;
  if (!n) { app.replaceChildren(pageHead(t("All cases"), `0 ${t("cases")}.`), emptyState("inbox", "No cases yet. Report a shortage to start one.", reportButton())); return; }
  const toggle = h("div", { class: "rl-seg", role: "group", "aria-label": t("View") });
  const sub = `${n} ${t(n === 1 ? "case" : "cases")}. ${t("Sorted by urgency, then deadline.")}`;
  const board = () => {
    const shown = items.filter(FILTERS[state.filter] || FILTERS.all);
    const inCols = new Set([...BOARD.flatMap(([, states]) => states), ...TERMINAL]);
    const cols = [...BOARD.map(([label, states, tone]) => [t(label), (c) => states.includes(c.state), tone]),
      [t("Planning"), (c) => !inCols.has(c.state), "ai"], [t("Done"), (c) => TERMINAL.includes(c.state), "ok"]];
    return h("div", { class: "board" }, cols.map(([label, pick, tone]) => {
      const rows = shown.filter((v) => pick(v.case));
      return h("section", { class: "col " + tone, "aria-label": label }, h("div", { class: "col-head" }, h("strong", {}, label), h("span", { class: "rl-badge neutral" }, String(rows.length))),
        ...(rows.length ? rows.map((v) => h("button", { class: "tile " + (v.case.urgency || ""), onclick: () => go("cases", v.case.case_id) },
          h("div", { class: "small", style: "font-weight:600" }, mname(v.case.medicine_id)), h("div", { class: "tiny muted" }, fname(v.case.recipient_id)),
          h("div", { class: "row", style: "margin-top:6px;gap:6px" }, overdueChip(v), v.case.urgency ? chip(v.case.urgency, v.case.urgency) : null, h("span", { class: "tiny muted" }, `${v.case.need_qty} units`)),
          h("div", { class: "tiny muted", style: "margin-top:4px" }, human(v.case.state)))) : [h("div", { class: "tiny muted empty-col" }, "—")]));
    }));
  };
  const drawToggle = () => toggle.replaceChildren(...[["list", t("List")], ["board", t("Board")]].map(([k, label]) =>
    h("button", { type: "button", "aria-pressed": String(state.view === k), onclick: () => { state.view = k; localStorage.setItem("view", k); drawToggle(); draw(); } }, label)));
  drawToggle();
  const body = h("div", { class: "rl-stack" });
  const draw = () => {
    const shown = items.filter(FILTERS[state.filter] || FILTERS.all);
    body.replaceChildren(state.view === "board" ? board() : shown.length ? h("div", {}, triageTable(shown, t("All cases"))) : h("div", { class: "rl-panel rl-muted" }, t("No cases match this filter.")));
  };
  draw();
  const counts = { all: n, mine: items.filter(isMine).length, overdue: items.filter(isLate).length };
  app.replaceChildren(pageHead(t("All cases"), sub, h("div", { class: "rl-row rl-wrap" }, toggle, filterSeg(counts, draw))), body);
}

// ---------------------------------------------------------------- command palette (Ctrl/Cmd+K)
let paletteOpen = false;
async function openPalette() {
  if (!state.user || paletteOpen) return;
  paletteOpen = true;
  if (!state.casesCache.length) state.casesCache = await api("/cases").catch(() => []);
  const items = [
    ...[["overview", "Overview"], ["inbox", "Inbox"], ["cases", "All cases"], ["availability", "Availability"], ["reports", "Reports"], ["chat", "Field Chat"], ["report", "Report a shortage"]].map(([id, l]) => ({ label: t(l), hint: "Go to", run: () => go(id) })),
    { label: state.lang === "hi" ? "Switch to English" : "हिन्दी में बदलें", hint: "Language", run: () => { state.lang = state.lang === "hi" ? "en" : "hi"; localStorage.setItem("lang", state.lang); render(); } },
    { label: state.view === "board" ? "Show cases as a list" : "Show cases as a board", hint: "View", run: () => { state.view = state.view === "board" ? "list" : "board"; localStorage.setItem("view", state.view); go("cases"); } },
    ...state.casesCache.map((v) => ({ label: `${mname(v.case.medicine_id)} · ${fname(v.case.recipient_id)}`, hint: human(v.case.state), run: () => go("cases", v.case.case_id) })),
    { label: t("Sign out"), hint: "Account", run: signOut },
  ];
  const input = h("input", { class: "pal-input", placeholder: t("Search or jump to") + "…", "aria-label": "Search", role: "combobox", "aria-expanded": "true", "aria-controls": "pal-list" });
  const list = h("ul", { class: "pal-list", id: "pal-list", role: "listbox" });
  const dlg = h("dialog", { class: "palette", "aria-label": "Command palette" }, input, list, h("div", { class: "tiny muted pal-foot" }, "↑↓ to move · Enter to open · Esc to close"));
  let shown = items, sel = 0;
  const draw = () => {
    list.replaceChildren(...(shown.length ? shown.map((it, i) => h("li", { role: "option", "aria-selected": String(i === sel), class: i === sel ? "sel" : "", onclick: () => choose(i) }, h("span", {}, it.label), h("span", { class: "tiny muted" }, it.hint)))
      : [h("li", { class: "tiny muted" }, "No match")]));
  };
  const close = () => { dlg.close(); dlg.remove(); paletteOpen = false; };
  const choose = (i) => { const it = shown[i]; close(); if (it) it.run(); };
  input.addEventListener("input", () => { const q = input.value.toLowerCase(); shown = items.filter((it) => it.label.toLowerCase().includes(q) || it.hint.toLowerCase().includes(q)); sel = 0; draw(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { sel = Math.min(sel + 1, shown.length - 1); draw(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); draw(); e.preventDefault(); }
    else if (e.key === "Enter") choose(sel);
  });
  dlg.addEventListener("close", () => { dlg.remove(); paletteOpen = false; });
  dlg.addEventListener("click", (e) => { if (e.target === dlg) close(); });
  document.body.append(dlg); draw(); dlg.showModal(); input.focus();
}
document.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); } });

// ---------------------------------------------------------------- confirm dialog for consequential decisions
function confirmDecision({ title, lines, confirmLabel, danger = false, requireAck = true }) {
  return new Promise((resolve) => {
    const ack = h("input", { type: "checkbox", id: "ack" });
    const ok = h("button", { type: "button", class: "rl-btn " + (danger ? "danger" : "approve"), disabled: requireAck }, danger ? null : icon("check", 16), confirmLabel);
    const dlg = h("dialog", { class: "rl-dialog confirm", "aria-labelledby": "confirm-title" },
      h("header", {}, h("div", { class: "rl-label" }, t("Final step")), h("h2", { id: "confirm-title", class: "rl-serif rl-dialog-title" }, title)),
      h("div", { class: "body" },
        h("p", { class: "rl-muted" }, t("The AI proposed this and code checked it. The decision, and the record of who made it, is yours.")),
        h("div", { class: "rl-sum" }, lines.map((l) => h("div", {}, h("span", {}, l)))),
        requireAck ? h("label", { class: "rl-check", for: "ack" }, ack, h("span", {}, t("I have read the plan and I decide"))) : null),
      h("footer", {}, h("button", { type: "button", class: "rl-btn ghost", onclick: () => dlg.close("no") }, t("Go back")), ok));
    ack.addEventListener("change", () => { ok.disabled = !ack.checked; });
    ok.addEventListener("click", () => dlg.close("yes"));
    dlg.addEventListener("close", () => { const yes = dlg.returnValue === "yes"; dlg.remove(); resolve(yes); });
    document.body.append(dlg); dlg.showModal();
  });
}

// ---------------------------------------------------------------- case detail
// Actions that report a problem rather than move the case forward; the guide never suggests them.
const PROBLEM_ACTIONS = new Set(["reject", "modify", "request_info", "facility_refutes", "source_stock_invalid", "transit_failed", "transport_unavailable", "authorise_closure", "reject_receipt"]);
const NEEDS_REASON = new Set(["reject", "modify", "request_info", "facility_refutes", "source_stock_invalid", "transit_failed", "transport_unavailable", "authorise_closure", "accept_discrepancy", "reject_receipt"]);
const BTN = { approve: "approve", confirm_dispatch: "primary", facility_confirms: "primary", confirm_receipt: "primary", mark_in_transit: "primary", request_info: "ghost",
  new_option: "primary", reject: "danger", facility_refutes: "danger", authorise_closure: "danger", reject_receipt: "danger", accept_discrepancy: "primary", transport_unavailable: "danger", transit_failed: "danger" };
const BTN_ORDER = { ghost: 0, "": 1, danger: 2, primary: 3, approve: 4 };   // the approving button is always last, on the right
const TAB_NAMES = { inbox: "Inbox", cases: "All cases", overview: "Overview", availability: "Availability", reports: "Reports", chat: "Field Chat", report: "Report a shortage", access: "Access" };

async function renderCase(app, id) {
  const v = await api("/cases/" + id);
  if (state.caseId !== id) return; // the reader moved on while this was loading
  const c = v.case, ins = v.insights || {};
  const guide = await guideInfo(c, v);
  const where = t(TAB_NAMES[state.tab] || "Inbox");
  renderCrumb([h("a", { href: "#/" + state.tab, "aria-label": `${t("Back")}: ${where}`, onclick: (e) => { e.preventDefault(); go(state.tab); } }, where), h("strong", {}, mname(c.medicine_id) + " · " + fname(c.recipient_id))]);
  const left = [briefingPanel(ins), coverPanel(v), transferPanel(c, v, ins), reconCard(v.events), agentCard(ins, v), usageCard(v.usage)].filter(Boolean);
  const right = [provenancePanel(c, v, ins), checksPanel(c, v), h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("Audit trail")), h("span", { class: "rl-sm rl-muted" }, `${v.events.length} ${t("events, append-only")}`)), timeline(v.events))];
  app.replaceChildren(decisionBar(c, v, guide), h("div", { class: "rl-split" }, h("div", { class: "rl-stack" }, left), h("div", { class: "rl-stack" }, right)));
}

function coverFrom(events) {
  const open = (events || []).find((e) => e.action === "open");
  const calc = open && open.payload && open.payload.calc ? open.payload.calc : "";
  const days = /=\s*([\d.]+) days of cover/.exec(calc), target = /need = (\d+) d x/.exec(calc), per = /\/\s*([\d.]+) per day/.exec(calc);
  return days ? { days: parseFloat(days[1]), target: target ? parseInt(target[1], 10) : 30, perDay: per ? parseFloat(per[1]) : null } : null;
}

// The one number that drives urgency: zones at 3 and 7 days, a pin for where this case stood when it opened.
function coverPanel(v) {
  const cv = coverFrom(v.events);
  if (!cv) return null;
  const lvl = cv.days < 3 ? "critical" : cv.days < 7 ? "medium" : "ok", pct = Math.max(2, Math.min(100, (cv.days / cv.target) * 100));
  const word = lvl === "critical" ? t("Critical: under 3 days") : lvl === "medium" ? t("Low: under 7 days") : t("Enough cover");
  return h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("Stock cover"))),
    h("div", { class: "rl-gauge " + lvl },
      h("div", { class: "rl-gauge-top" }, h("span", { class: "n" }, cv.days.toFixed(1)), h("span", { class: "rl-muted" }, t("days of cover when the case opened")), badge(lvl === "ok" ? "ok" : lvl, word)),
      h("div", { class: "rl-gauge-bar", style: `--z1:${(3 / cv.target) * 100}%;--z2:${(4 / cv.target) * 100}%`, role: "img", "aria-label": `${cv.days.toFixed(1)} ${t("days of cover left")}, ${t("target")} ${cv.target}` },
        h("i"), h("i"), h("i"), h("div", { class: "rl-gauge-fill", style: `width:${pct}%` }), h("div", { class: "rl-gauge-pin", style: `left:${pct}%` })),
      h("div", { class: "rl-gauge-scale" }, h("span", {}, "0"), h("span", {}, "3"), h("span", {}, "7"), h("span", {}, `${t("target")} ${cv.target} ${t("days")}`)),
      cv.perDay ? h("div", { class: "rl-muted rl-sm" }, `${t("Uses about")} ${cv.perDay} ${t("units a day")}`) : null));
}

// The case header and the decision in one band (urgency, title, four facts, and what only a person can do).
function decisionBar(c, v, guide) {
  const w = TERMINAL.includes(c.state) ? null : v.waiting_on, plan = v.plan, now = dataNow([v]), hi = state.lang === "hi";
  const title = hi ? `${fname(c.recipient_id)} ${t("for")} ${mname(c.medicine_id)}` : `${mname(c.medicine_id)} ${t("for")} ${fname(c.recipient_id)}`;
  const approverWho = w && w.scope === "approver" ? personaFor(c, w) : null;
  const ms = w && w.due_at ? Date.parse(w.due_at) - now : null;
  const facts = [
    [t("units needed"), c.need_qty != null ? nf(c.need_qty) : "—", ""],
    [t("units proposed"), plan ? nf(plan.total_qty) : "—", plan ? `${plan.lines.length} ${t(plan.lines.length === 1 ? "leg" : "legs")}` : t("No plan yet")],
    [t("Approver"), c.required_approver ? t(human(c.required_approver)) : "—", c.approved_by ? `${t("approved by")} ${personName(c.approved_by)}` : approverWho ? shortName(approverWho.name) + (approverWho.id === state.user.id ? ` (${t("you")})` : "") : t("must approve")],
    [t("Due"), ms == null ? "—" : spanText(ms), ms == null ? (TERMINAL.includes(c.state) ? t(human(c.state)) : t("Automatic step")) : w.overdue ? `${t("past deadline")} · ${t("reminder")} ${w.level} ${t("of")} 3` : t(w.what)],
  ];
  const [act, extra] = v.my_actions.length ? decisionAct(c, v, guide) : waitingBand(c, v, guide, w);
  return h("section", { class: "rl-decision", "aria-label": t("Decision") },
    h("div", { class: "rl-decision-top" },
      h("div", { class: "rl-row rl-wrap" }, c.urgency ? chip(c.urgency, c.urgency) : null, overdueChip(v), chip(c.state, "state-" + c.state), h("span", { class: "rl-mono rl-muted" }, c.case_id)),
      h("h1", {}, title), h("div", { class: "rl-muted" }, `${human(t("opened"))} ${when(c.opened_at)}`)),
    h("div", { class: "rl-facts" }, facts.map(([label, value, note]) => h("div", {}, h("div", { class: "rl-label" }, label), h("div", { class: "v" }, value), note ? h("div", { class: "rl-muted rl-sm" }, note) : null))),
    act, extra);
}

// Not your turn: read everything, act on nothing. Says who is waited on and what they owe.
function waitingBand(c, v, guide, w) {
  const late = !!(w && w.overdue);
  const title = w ? `${t("Waiting on")} ${whoIsWaitedOn(c, w)}` : t("Next step");
  const sub = w ? `${t("Needed")}: ${t(w.what)}. ${t("You can read everything but cannot act.")}`
    : c.state === "resolved" ? t("This case is resolved. Nothing more is needed.") : TERMINAL.includes(c.state) ? t("This case is closed.") : t("This case is waiting on an automatic step.");
  const act = h("div", { class: "rl-decision-act locked" },
    h("div", { class: "rl-row" }, icon("lock", 16), h("div", {}, h("b", {}, title), h("div", { class: "rl-sm rl-muted" }, sub))),
    w ? badge(late ? "overdue" : "ok", late ? `${t("overdue")} · ${t("reminder")} ${w.level} ${t("of")} 3` : t("on time")) : null);
  const kids = [
    late ? h("div", { class: "notice warn small" }, t("Reminders have gone out in Field Chat") + (w.level >= 2 ? ` ${t("and the district officer has been alerted.")}` : ".") + ` ${t("The system never decides in someone's place.")}`) : null,
    guide ? h("div", {}, h("div", { class: "rl-label" }, t("Guided demo")), h("p", { class: "rl-sm" }, guide.text), switchButton(guide)) : null,
  ].filter(Boolean);
  return [act, kids.length ? h("div", { class: "rl-decision-extra" }, kids) : null];
}

// An AI briefing is advisory: dashed edge, a badge, and cited records the reader can open.
function briefingPanel(ins) {
  const b = ins.briefing, hi = state.lang === "hi";
  if (!b) return null;
  const ai = b.source === "agent", trace = ins.investigation && ins.investigation.trace;
  const seen = new Set(), refs = [...((ins.investigation && ins.investigation.evidence) || []), ...((ins.plan_choice && ins.plan_choice.evidence) || [])]
    .filter((e) => !seen.has(e.ref) && seen.add(e.ref));
  const open = h("div", { "aria-live": "polite" });
  const chips = refs.map((e, i) => h("button", { type: "button", class: "rl-source", title: t("Show what the agent read"), onclick: () => showSource(open, e, trace) },
    h("span", { class: "rl-mono rl-ref" }, "R" + (i + 1)), h("span", { class: "rl-source-text" }, pretty(e.claim))));
  return h("section", { class: ai ? "rl-brief" : "rl-panel", "aria-label": ai ? t("AI briefing") : t("Standard summary") },
    h("div", { class: "rl-row rl-spread rl-wrap" }, h("span", { class: "rl-badge " + (ai ? "ai" : "neutral") }, ai ? icon("spark", 13) : null, ai ? t("AI briefing") : t("Standard summary")),
      h("span", { class: "rl-sm rl-muted" }, ai ? t("Check it against the verified plan below") : t("AI was unavailable; this is the rules' own summary."))),
    h("h2", { class: ai ? "" : "rl-serif" }, pretty(hi ? b.headline_hi : b.headline_en)), h("p", {}, pretty(hi ? b.body_hi : b.body_en)),
    chips.length ? h("div", { class: "rl-sources" }, chips) : null, open);
}
function showSource(open, e, trace) {
  const hit = (trace || []).find((x) => String(x.result).includes(String(e.ref).split(":").pop()));
  open.replaceChildren(h("pre", { class: "src" }, hit ? `${hit.tool}(${JSON.stringify(hit.args)})\n${hit.result}` : t("This reference was read during the run; its text is in the audit trail.")));
}

// The proposed transfer on the real facility coordinates, the legs with big quantities, and the verified options.
function transferPanel(c, v, ins) {
  const plan = v.plan;
  if (!plan) return null;
  const chosen = plan.lines.map((l) => l.source_id), pc = ins.plan_choice, ok = plan.verifier_violations.length === 0;
  const alt = pc && pc.options ? pc.options.filter((o) => o.option_id !== plan.option_id).flatMap((o) => o.source_ids).filter((x) => !chosen.includes(x)) : [];
  const routes = [...alt.map((f) => ({ from: f, to: c.recipient_id, kind: "alt" })), ...chosen.map((f) => ({ from: f, to: c.recipient_id, kind: "chosen" }))];
  const rec = state.facilities[c.recipient_id];
  const legs = plan.lines.map((l) => {
    const km = kmBetween(state.facilities[l.source_id], rec);
    return h("div", { class: "rl-leg" }, h("div", { class: "q" }, nf(l.quantity), h("small", {}, t("units"))),
      h("div", {}, h("div", { class: "rl-leg-route" }, fname(l.source_id), " ", icon("arrow", 14), " ", fname(c.recipient_id)),
        h("div", { class: "rl-muted rl-sm" }, `${t("Batch")} `, h("span", { class: "rl-mono" }, l.batch_no), ` · ${t("expires")} ${day(l.expiry)}` + (km != null ? ` · ${t("about")} ${km.toFixed(0)} km ${t("straight line")}` : ""))),
      badge(ok ? "verified" : "medium", ok ? t("Rules verified") : t("Check failed")));
  });
  const options = pc && pc.options && pc.options.length > 1 ? h("div", { class: "rl-opts", "aria-label": t("Options the rules verified") }, pc.options.map((o) => {
    const picked = o.option_id === pc.option_id;
    return h("div", { class: "rl-opt" + (o.option_id === plan.option_id ? " sel" : ""), "aria-current": o.option_id === plan.option_id ? "true" : null },
      h("span", { class: "rl-radio", "aria-hidden": "true" }),
      h("span", {}, h("div", { class: "rl-leg-route" }, (o.source_ids || []).map(fname).join(" + ")), h("div", { class: "rl-muted rl-sm" }, `${nf(o.units)} ${t("units")}` + (o.rank === 1 ? ` · ${t("the rules' default")}` : ""))),
      picked ? badge("ai", t("AI chose this")) : badge("verified", t("Verified")));
  })) : null;
  return h("div", { class: "rl-panel" },
    h("div", { class: "rl-panel-head" }, h("h2", {}, t("Transfer plan")), h("span", { class: "rl-sm rl-muted" }, t("Straight-line distances. Roads are longer."))),
    districtMap({ routes, recipient: c.recipient_id, focus: [c.recipient_id, ...chosen, ...alt], fit: [c.recipient_id, ...chosen, ...alt] }),
    plan.requires_verification.length ? h("div", { class: "notice warn" }, `${t("Verify stock physically first at")}: ` + plan.requires_verification.map(fname).join(", ")) : null,
    h("div", { class: "rl-legs" }, legs), options,
    plan.tradeoffs.length ? h("div", {}, h("div", { class: "rl-label" }, t("Trade-offs")), h("ul", { class: "rl-tradeoffs" }, plan.tradeoffs.map((x) => h("li", { class: "rl-sm" }, pretty(x))))) : null,
    h("p", { class: "rl-sm rl-muted" }, `${t("Approver rule")} ${plan.approver_rule_id}: ${plan.approver_rule}`));
}

// AI proposed, code verified, a person approves: where this case stands on each.
function provenancePanel(c, v, ins) {
  const plan = v.plan, ok = !!plan && plan.verifier_violations.length === 0, used = !!(ins.investigation || ins.plan_choice);
  const past = ["approved", "dispatched", "in_transit", "received", "reconciled", "resolved"].includes(c.state);
  const w = v.waiting_on, who = c.approved_by ? personName(c.approved_by) : (w && w.scope === "approver" && personaFor(c, w) ? shortName(personaFor(c, w).name) : human(c.required_approver || "approver"));
  const steps = [
    { actor: "ai", state: plan ? "done" : "pending", title: used ? t("AI proposed") : t("Rules proposed"),
      detail: used ? `${t("Investigated the cause and chose among verified options.")} ${t("Cannot approve.")}` : plan ? t("The deterministic rules proposed the plan.") : t("No plan yet") },
    { actor: "code", state: ok ? "done" : "pending", title: t("Code verified"), detail: plan ? (ok ? t("Quantities, expiry, eligibility and approver rule checked by a second verifier.") : t("The independent check failed.")) : t("Not yet") },
    { actor: "human", state: c.approved_by || past ? "done" : c.state === "awaiting_approval" ? "now" : "pending",
      title: c.approved_by ? `${t("Approved by")} ${who}` : `${who} ${t("must approve")}`,
      detail: c.approved_by ? t("A person decided, and the record names them.") : `${human(c.required_approver || "")}. ${t("Nothing moves until a person decides.")}` },
  ];
  const STATE = { done: "Done", now: "Waiting", pending: "Not yet" }, ICONS = { ai: "spark", code: "check", human: "user" };
  return h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("Who decided what"))),
    h("ol", { class: "rl-prov", "aria-label": t("Who decided what") }, steps.map((x) => h("li", { class: `${x.actor} ${x.state}` },
      h("span", { class: "dot" }, icon(x.state === "done" && x.actor === "human" ? "check" : ICONS[x.actor], 16)),
      h("div", {}, h("div", { class: "rl-row rl-spread" }, h("span", { class: "who" }, x.title), h("span", { class: "state" }, t(STATE[x.state]))), h("div", { class: "rl-muted rl-sm" }, x.detail))))));
}

// Every check the code ran, and what is still a person's to do.
function checksPanel(c, v) {
  const p = v.plan, ok = !p || p.verifier_violations.length === 0;
  const rows = [
    [true, t("AI proposed. It cannot approve, dispatch or close.")], [true, t("Code computed every quantity and eligibility.")],
    ...(p ? [[ok, t("Every quantity re-computed by a second, independent verifier")], [true, t("Only batches that expire after the transfer window")],
      [!p.requires_verification.length, t("Source stock does not need a physical check")], [true, `${t("Approver chosen by rule")} ${p.approver_rule_id}`]] : []),
    [!!c.approved_by, c.approved_by ? `${t("Approved by")} ${personName(c.approved_by)}.` : t("A person with authority still has to decide.")],
  ];
  return h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("Safety checks"))),
    h("ul", { class: "rl-checks" }, rows.map(([yes, x]) => h("li", { class: yes ? "" : "pending" }, h("span", { class: "g" }, icon(yes ? "check" : "clock", 13)), h("span", {}, x)))));
}

// Everything the agents did, in order, with the evidence they cited. Always labelled as advisory.
function agentCard(ins, v) {
  const inv = ins.investigation, pc = ins.plan_choice, br = ins.briefing, fb = ins.agent_fallback;
  if (!inv && !pc && !fb) return null;
  const steps = [];
  if (inv) steps.push(h("li", { class: "step done" }, h("span", { class: "pin ai" }, "1"),
    h("div", { class: "who" }, h("span", { class: "rl-badge ai" }, "Investigator"), `Why it happened: ${human(inv.root_cause)}`,
      h("span", { class: "row", style: "gap:6px" }, h("span", { class: "meter", title: "confidence" }, h("i", { style: `width:${pct(inv.confidence)}` })), h("span", { class: "tiny muted" }, pct(inv.confidence) + " confident"))),
    h("div", { class: "tiny muted" }, `${(inv.trace || []).length} tool calls`),
    h("p", { class: "small" }, pretty(inv.summary)), evidenceChips(inv.evidence, inv.trace),
    (inv.data_issues || []).length ? h("div", { class: "notice small" }, h("strong", {}, "Data issues the agent flagged: "), pretty((inv.data_issues || []).join(" "))) : null, traceList(inv.trace)));
  if (pc) steps.push(h("li", { class: "step done" }, h("span", { class: "pin ai" }, "2"),
    h("div", { class: "who" }, h("span", { class: "rl-badge ai" }, "Planner"), `Chose option ${pc.option_id}` + (pc.chosen_rank > 1 ? `, not the rules' default (${pc.rules_first_choice})` : ", the rules' default")),
    h("p", { class: "small" }, pretty(pc.rationale)), (pc.concerns || []).map((x) => h("div", { class: "small" }, h("span", { class: "bad" }, "⚠ "), pretty(x))), evidenceChips(pc.evidence, inv && inv.trace)));
  if (br) steps.push(h("li", { class: "step done" }, h("span", { class: "pin ai" }, "3"),
    h("div", { class: "who" }, h("span", { class: "rl-badge " + (br.source === "agent" ? "ai" : "neutral") }, "Communicator"), br.source === "agent" ? "Drafted the briefing in English and Hindi" : "AI unavailable: used the standard summary"),
    h("div", { class: "tiny muted" }, br.source === "agent" ? "Every number in the briefing was checked against the plan by code." : "")));
  if (fb) steps.push(h("div", { class: "notice warn small" }, `The ${fb.agent} step was skipped (${human(fb.reason)}). The deterministic rules were used instead, and this was recorded.`));
  const stage = h("div", { class: "replay", hidden: true, "aria-live": "polite" });
  const btn = h("button", { class: "rl-btn", onclick: () => replayRun(stage, inv && inv.trace, btn) }, "▶ " + t("Replay agent run"));
  return h("div", { class: "rl-panel rl-ai" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("Agent activity")), h("div", { class: "row" }, inv && inv.trace && inv.trace.length ? btn : null, h("span", { class: "rl-badge ai" }, "AI · advisory only"))),
    stage, h("ol", { class: "run" }, steps));
}

// Re-plays the investigator's recorded tool calls one at a time, like watching it work.
function replayRun(stage, trace, btn) {
  if (!trace || !trace.length) return;
  stage.hidden = false; stage.classList.add("running"); stage.replaceChildren(h("div", { class: "tiny muted" }, "Replaying the recorded run. Nothing is being called live."));
  btn.disabled = true;
  let i = 0;
  const next = () => {
    if (i >= trace.length) {
      stage.append(h("div", { class: "line done" }, h("span", { class: "g" }, "✓"), h("span", {}, "Finished. Findings below."))); stage.classList.remove("running"); btn.disabled = false; return;
    }
    const t0 = trace[i++];
    const row = h("div", { class: "line" }, h("span", { class: "spinner sm", "aria-hidden": "true" }), h("code", {}, t0.tool), h("span", { class: "mono muted" }, JSON.stringify(t0.args)));
    stage.append(row);
    setTimeout(() => { row.replaceChildren(h("span", { class: "g " + (t0.failed ? "bad" : "ok") }, t0.failed ? "✗" : "✓"), h("code", {}, t0.tool), h("span", { class: "mono muted" }, JSON.stringify(t0.args)),
      h("div", { class: "tiny muted out" }, String(t0.result).slice(0, 160))); next(); }, matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 420);
  };
  next();
}

function evidenceChips(evidence, trace) {
  if (!evidence || !evidence.length) return null;
  const open = h("div", {});
  return h("div", {}, evidence.map((e) => h("div", { class: "small", style: "margin:4px 0" },
    "• " + pretty(e.claim) + " ",
    h("button", { type: "button", class: "ref", title: t("Show what the agent read"), onclick: () => showSource(open, e, trace) }, e.ref))), open);
}

function traceList(trace) {
  if (!trace || !trace.length) return null;
  return h("details", { style: "margin-top:6px" }, h("summary", {}, `${trace.length} tool call${trace.length === 1 ? "" : "s"} the agent made`),
    trace.map((x) => h("details", { class: "tool" }, h("summary", {}, h("code", {}, x.tool), " ", h("span", { class: "mono muted" }, JSON.stringify(x.args)), x.failed ? h("span", { class: "bad" }, " failed") : null),
      h("pre", { class: "src" }, String(x.result)))));
}

function usageCard(u) {
  if (!u || !u.calls) return null;
  return h("div", { class: "rl-panel" }, h("h2", {}, t("AI usage on this case")),
    h("div", { class: "numbers" }, [["calls", u.calls], ["tokens", u.tokens.toLocaleString()], ["cost", usd(u.cost_usd)], ["replayed", u.replayed]]
      .map(([l, x]) => h("div", {}, h("div", { class: "v", style: "font-size:18px" }, String(x)), h("div", { class: "l" }, l)))));
}

function decisionAct(c, v, guide) {
  const reason = h("textarea", { class: "rl-reason", placeholder: t("Reason (required for reject, modify, more information, refute, close)"), "aria-label": t("Reason") });
  const msg = h("div", { "aria-live": "polite" });
  const normal = v.my_actions.filter((a) => a !== "confirm_receipt");
  const post = async (action, payload = {}, btn = null) => {
    msg.replaceChildren();
    if (btn) btn.disabled = true;
    try {
      await api(`/cases/${c.case_id}/actions`, { method: "POST", body: { action, reason: reason.value, payload } });
      toast(actionLabel(action) + " ✓");
      render();
    } catch (e) { msg.replaceChildren(err(e)); if (btn) btn.disabled = false; }
  };
  const vehicle = h("input", { class: "rl-input", placeholder: t("Vehicle or driver (optional)"), maxlength: "80", "aria-label": t("Vehicle") });
  const plan = v.plan;
  const summary = plan ? [`${plan.total_qty} units of ${mname(c.medicine_id)}`, plan.lines.map((l) => fname(l.source_id)).join(" + ") + " → " + fname(c.recipient_id), `Approver rule ${plan.approver_rule_id}: ${plan.approver_rule}`] : [];
  const receipt = v.my_actions.includes("confirm_receipt") ? receiptForm(plan, post) : null;
  const buttons = [...normal].sort((x, y) => BTN_ORDER[BTN[x] || ""] - BTN_ORDER[BTN[y] || ""]).map((a) => {
    const b = h("button", { type: "button", class: "rl-btn " + (BTN[a] || "") }, a === "approve" ? icon("check", 16) : null, a === "approve" ? t("Review and approve") : actionLabel(a));
    b.addEventListener("click", async () => {
      if (a === "approve" || a === "confirm_dispatch") { if (!(await confirmDecision({ title: actionLabel(a) + "?", lines: summary, confirmLabel: t("Confirm") }))) return; }
      post(a, a === "confirm_dispatch" && vehicle.value.trim() ? { vehicle: vehicle.value.trim() } : {}, b);
    });
    return b;
  });
  const needsReason = normal.some((a) => NEEDS_REASON.has(a)), dispatch = normal.includes("confirm_dispatch");
  const hint = normal.includes("approve") ? t("Approving starts dispatch. Rejecting returns the case to the planner.") : t("Decisions are recorded under your name.");
  const act = h("div", { class: "rl-decision-act" },
    h("div", { class: "rl-act-text" }, h("b", {}, t("Your decision")), h("div", { class: "rl-sm rl-muted" }, hint),
      needsReason ? reason : null, dispatch ? vehicle : null,
      dispatch ? h("div", { class: "rl-sm rl-muted" }, t("The arrival time is estimated from distance; the case is flagged if the load is late.")) : null),
    h("div", { class: "rl-row rl-wrap" }, buttons));
  const kids = [guide ? h("div", {}, h("div", { class: "rl-label" }, t("Guided demo")), h("p", { class: "rl-sm" }, guide.text), switchButton(guide)) : null, receipt, msg].filter(Boolean);
  return [act, h("div", { class: "rl-decision-extra" }, kids)];
}

function receiptForm(plan, post) {
  const lines = plan ? plan.lines : [{ batch_no: "", quantity: 0 }];
  const inputs = lines.map((l) => ({ batch: h("input", { class: "rl-input", value: l.batch_no, "aria-label": "Batch" }), qty: h("input", { class: "rl-input", type: "number", min: "0", value: l.quantity, "aria-label": "Quantity received" }) }));
  return h("div", { class: "receipt" }, h("h3", {}, "Confirm what actually arrived"),
    inputs.map((i) => h("div", { class: "row", style: "margin-bottom:6px" }, i.batch, i.qty)),
    h("button", { class: "rl-btn primary", onclick: () => post("confirm_receipt", { lines: inputs.map((i) => ({ batch_no: i.batch.value, quantity: parseInt(i.qty.value || "0", 10) })) }) }, "Confirm receipt"));
}

function describe(e) {
  const p = e.payload || {}, bits = [];
  if (e.action === "open") bits.push(p.calc);
  if (e.action === "record_findings") {
    bits.push("Likely cause: " + human(p.root_cause));
    for (const f of p.findings || []) for (const ev of f.evidence) bits.push("• " + ev);
  }
  if (e.action === "sources_found") for (const x of p.sources || []) bits.push(`${fname(x.facility_id)}: ${human(x.eligibility)}, ${x.transferable_qty} transferable. ${x.calc}`);
  if (e.action === "submit_plan") bits.push(`Option ${p.option_id}: ${p.total_qty} units from ${(p.source_ids || []).map(fname).join(", ")}. Approver: ${human(p.required_approver)} (${p.approver_rule_id}). Independent check: ${p.verifier_violations.length ? "FAILED" : "passed"}.`);
  if (e.action === "annotate" && p.kind !== "overdue") {
    if (p.kind === "investigation") bits.push(`AI analysis: ${human(p.root_cause)} (${pct(p.confidence)}). ${p.summary}`);
    else if (p.kind === "plan_choice") bits.push(`AI planner chose ${p.option_id}: ${p.rationale}`);
    else if (p.kind === "briefing") bits.push(p.headline_en);
    else if (p.kind === "agent_fallback") bits.push(`${p.agent} unavailable: ${p.reason}`);
  }
  if (e.action === "confirm_receipt") bits.push(`Received ${p.received_qty} units.`);
  if (e.action === "confirm_dispatch" && p.dispatched_qty) bits.push(`Handed over ${p.dispatched_qty} units` + (p.vehicle ? ` · vehicle ${p.vehicle}` : "") + (p.eta ? ` · expected ${when(p.eta)}` : ""));
  if (e.action === "reconcile") bits.push(`Plan ${p.planned_qty} · sent ${p.dispatched_qty} · received ${p.received_qty}: ${human(p.status)}` + (p.discrepancies && p.discrepancies.length ? `, ${p.discrepancies.length} batch difference(s)` : ""));
  if (e.action === "resolve" && p.remaining_need) bits.push(`${p.remaining_need} units of the original need are still open.`);
  if (e.action === "annotate" && p.kind === "overdue") bits.push(`Reminder ${p.level} of 3: waiting for ${t(p.what)} (${p.hours_late} h late).`);
  return bits.filter(Boolean);
}
function timeline(events) {
  return h("ol", { class: "rl-time", "aria-label": t("Audit trail") }, events.map((e) => {
    const kind = e.actor.kind === "human" ? "human" : e.action === "annotate" ? "ai" : "code";
    const lines = describe(e);
    return h("li", { class: kind },
      h("time", { datetime: e.at, title: when(e.at) }, String(e.at).slice(11, 16)), h("i", { "aria-hidden": "true" }),
      h("div", {}, h("div", { class: "rl-tl-title" }, human(e.action)),
        h("div", { class: "rl-muted rl-sm" }, `→ ${human(e.to_state)} · ${day(e.at)} · ${e.actor.kind === "human" ? e.actor.id + (e.actor.role ? " (" + human(e.actor.role) + ")" : "") : e.actor.kind}`),
        e.reason ? h("div", { class: "rl-sm" }, "“" + e.reason + "”") : null,
        lines.length ? (lines.join(" ").length > 220
          ? h("details", { class: "rl-more" }, h("summary", { class: "rl-sm" }, t("Show details")), h("div", { class: "rl-sm" }, lines.map((x) => h("div", {}, pretty(x)))))
          : h("div", { class: "rl-sm" }, lines.map((x) => h("div", {}, pretty(x))))) : null,
        e.evidence_refs.length ? h("div", { class: "rl-mono rl-muted" }, e.evidence_refs.join("  ")) : null,
        h("div", { class: "rl-mono rl-muted" }, `#${e.seq} · ${e.rule_version}`)));
  }));
}

// ---------------------------------------------------------------- Field Chat
// One conversation per case: the list on the left, that case's messages on the right.
function renderChat(app, messages, cases) {
  const hi = state.lang === "hi";
  const head = pageHead(t("Field Chat"), "Messages to people in the field, simulated like WhatsApp. A reply is the same decision as a console button, recorded under your name.");
  if (!messages.length) { app.replaceChildren(head, emptyState("chat", hi ? "अभी कोई संदेश नहीं है।" : "No messages yet.", reportButton())); return; }

  const threads = new Map();
  for (const m of [...messages].sort((x, y) => x.id - y.id)) (threads.get(m.case_id) || threads.set(m.case_id, []).get(m.case_id)).push(m);
  const needsReply = (list) => list.some((m) => m.status === "open");
  const order = [...threads.keys()].sort((x, y) => needsReply(threads.get(y)) - needsReply(threads.get(x)) || threads.get(y).at(-1).id - threads.get(x).at(-1).id);
  if (!threads.has(state.chatCase)) state.chatCase = order[0];

  const info = (id) => cases.find((v) => v.case.case_id === id);
  const title = (id) => { const v = info(id); return v ? `${mname(v.case.medicine_id)} · ${fname(v.case.recipient_id)}` : id; };
  const text = (m) => pretty(hi ? m.text_hi : m.text_en);
  const to = (m) => t(human(m.to_role)) + (m.to_facility_id ? " · " + fname(m.to_facility_id) : "");

  const message = (m) => {
    const choice = m.status === "answered" ? m.choices.find((c) => c.id === m.answer_choice) : null;
    return [
      h("div", { class: "msg" + (m.status === "superseded" ? " old" : "") + (m.status === "open" ? " ask" : "") },
        h("div", { class: "msg-to" }, `${t("To")} ${to(m)}`),
        h("div", {}, text(m)),
        h("div", { class: "msg-meta" }, when(m.created_at) + (m.status === "superseded" ? " · " + t("no longer applies") : "")),
        m.status === "open" ? quickReplies(m) : null),
      m.status === "answered" ? h("div", { class: "msg mine" },
        h("div", {}, (choice ? (hi ? choice.label_hi : choice.label_en) : m.answer_choice) + (m.answer_quantity != null ? ` (${m.answer_quantity})` : "")),
        h("div", { class: "msg-meta" }, `${personName(m.answered_by)} · ${when(m.answered_at)}`)) : null,
    ];
  };

  const list = h("nav", { class: "chat-list", "aria-label": t("Conversations") });
  const thread = h("section", { class: "chat-thread", "aria-live": "polite" });
  const open = (id) => {
    state.chatCase = id;
    [...list.children].forEach((el) => el.setAttribute("aria-current", String(el.dataset.case === id)));
    const all = threads.get(id), old = all.filter((m) => m.status === "superseded"), current = all.filter((m) => m.status !== "superseded");
    const v = info(id);
    const body = h("div", { class: "chat-body" },
      old.length ? h("details", { class: "chat-old", open: !current.length }, h("summary", {}, `${t("Earlier updates")} (${old.length})`), h("div", { class: "chat-stack" }, old.map(message))) : null,
      current.map(message));
    thread.replaceChildren(
      h("header", { class: "chat-head" }, h("div", {}, h("h2", {}, title(id)), v ? chip(v.case.state, "state-" + v.case.state) : null),
        h("button", { class: "rl-btn", onclick: () => go("cases", id) }, t("View case") + " →")),
      body);
    body.scrollTop = body.scrollHeight;
  };
  list.append(...order.map((id) => {
    const all = threads.get(id), last = all.at(-1);
    return h("button", { "data-case": id, onclick: () => open(id) },
      h("span", { class: "chat-title" }, title(id), needsReply(all) ? h("span", { class: "rl-badge human" }, t("Reply needed")) : null),
      h("span", { class: "chat-snippet" }, text(last)));
  }));
  app.replaceChildren(head, h("div", { class: "rl-panel chat" }, list, thread));
  open(state.chatCase);
}
function quickReplies(m) {
  const L = state.lang, box = h("div", { class: "quick" }), note = h("div", {});
  const send = async (choice, quantity) => {
    try { await api(`/chat/${m.id}/reply`, { method: "POST", body: { choice, quantity } }); render(); }
    catch (e) { note.replaceChildren(err(e)); }
  };
  for (const c of m.choices) {
    if (c.needs_quantity) {
      const n = h("input", { type: "number", min: "0", placeholder: L === "hi" ? "संख्या" : "number", style: "width:90px", "aria-label": "Units received" });
      box.append(h("span", { class: "row" }, n, h("button", { onclick: () => send(c.id, parseInt(n.value || "0", 10)) }, L === "hi" ? c.label_hi : c.label_en)));
    } else box.append(h("button", { onclick: () => send(c.id) }, L === "hi" ? c.label_hi : c.label_en));
  }
  return h("div", {}, box, note);
}

// ---------------------------------------------------------------- report a shortage
function renderReport(app) {
  const own = state.user.facility_id;
  // The API lets the district officer report anywhere and everyone else only for their own facility.
  const choices = Object.values(state.facilities).filter((x) => state.user.role === "district_officer" || x.id === own);
  const f = h("select", { "aria-label": "Facility" }, choices.map((x) => h("option", { value: x.id }, fname(x.id))));
  const m = h("select", { "aria-label": "Medicine" }, Object.values(state.medicines).map((x) => h("option", { value: x.id }, `${x.name} ${x.strength}`)));
  const out = h("div", {});
  const go_ = h("button", { class: "rl-btn primary" }, t("Check and open case"));
  go_.addEventListener("click", async () => {
    go_.disabled = true;
    const agentsOn = state.health && state.health.agents && state.health.agents.enabled;
    out.replaceChildren(h("div", { class: "running-card" }, h("div", { class: "row" }, h("span", { class: "spinner", "aria-hidden": "true" }), h("strong", {}, agentsOn ? "Agents are working" : "Checking the records")),
      h("ol", { class: "progress-steps" }, ["Reading stock and usage records", "Deciding whether this is a real shortage", ...(agentsOn ? ["Investigator: reading orders and field notes", "Planner: choosing among verified options", "Communicator: drafting the English and Hindi briefing"] : ["Finding sources and building the plan"])].map((x, i) => h("li", { style: `animation-delay:${i * 0.9}s` }, x)))));
    try {
      const r = await api("/cases/detect", { method: "POST", body: { recipient_id: f.value, medicine_id: m.value } });
      if (!r.case || !r.case.case_id) { out.replaceChildren(h("div", { class: "notice" }, r.message || "No shortage on the current evidence.")); go_.disabled = false; }
      else { toast("Case opened"); go("cases", r.case.case_id); }
    } catch (e) { out.replaceChildren(err(e)); go_.disabled = false; }
  });
  go_.classList.add("block");
  app.replaceChildren(h("div", { class: "narrow" }, pageHead(t("Report a shortage"), "The system checks the stock records and usage first. If there is no real shortage it says so and opens nothing."),
    h("div", { class: "rl-panel form" }, h("label", {}, t("Facility"), f), h("label", {}, t("Medicine"), m), go_, out)));
}

// ---------------------------------------------------------------- who a case is waiting on (M5)
function whoIsWaitedOn(c, w) {
  if (w.scope === "recipient") return fname(c.recipient_id) + " staff";
  if (w.scope === "source") return (c.source_ids || []).map(fname).join(" / ") + " staff";
  if (w.scope === "approver") return human(w.role || "district_officer");
  return t("District officer");
}

// What was planned, what the source says it sent, what the recipient says arrived.
function reconCard(events) {
  const e = [...(events || [])].reverse().find((x) => x.action === "reconcile");
  if (!e) return null;
  const p = e.payload, tone = p.status === "matched" ? "ok" : "medium";
  const rows = (p.discrepancies || []).map((d) => h("tr", {}, h("td", { class: "mono" }, d.batch_no), h("td", {}, human(d.kind)),
    h("td", { class: "num" }, nf(d.planned)), h("td", { class: "num" }, nf(d.dispatched)), h("td", { class: "num" }, nf(d.received))));
  return h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, "Reconciliation"), h("span", { class: "rl-badge " + tone }, human(p.status))),
    h("div", { class: "numbers" }, [["planned", p.planned_qty], ["sent", p.dispatched_qty], ["received", p.received_qty]].map(([l, x]) => h("div", {}, h("div", { class: "v" }, String(x)), h("div", { class: "l" }, l)))),
    rows.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Batch", "Difference", "Planned", "Sent", "Received"].map((x, i) => h("th", { class: i > 1 ? "num" : "" }, x)))), h("tbody", {}, rows)) : null,
    h("p", { class: "tiny muted" }, "Compares what people reported. It cannot see the shelf."));
}

// ---------------------------------------------------------------- guided demo: who should act next, one click to become them
async function switchTo(userId) {
  try {
    const r = await api("/auth/login", { method: "POST", body: { user_id: userId } });
    state.token = r.token; sessionStorage.setItem("token", r.token); state.user = r.user; render();
  } catch (e) { toast(e.message); }
}
function personaFor(c, w) {
  const people = state.personas || [];
  if (w.scope === "recipient") return people.find((p) => p.role === "facility_incharge" && p.facility_id === c.recipient_id);
  if (w.scope === "source") return people.find((p) => (c.source_ids || []).includes(p.facility_id) && p.role !== "facility_incharge");
  if (w.scope === "approver") return people.find((p) => p.role === w.role && (p.role === "district_officer" || (c.source_ids || []).includes(p.facility_id))) || people.find((p) => p.role === w.role);
  return people.find((p) => p.role === "district_officer");
}
async function guideInfo(c, v) {
  if (!state.health || !state.health.demo_mode) return null;
  if (state.personas === undefined) state.personas = await api("/auth/personas").catch(() => null);
  if (!state.personas) return null;
  let text, who = null;
  const mine = v.my_actions.filter((a) => !PROBLEM_ACTIONS.has(a));
  if (TERMINAL.includes(c.state)) text = t("Open Reports to see how the district is doing, or report another shortage.");
  else if (mine.length) text = `${t("It is your turn")}: ${mine.map(actionLabel).join(", ")}. ${t("Read the plan, then decide.")}`;
  else if (v.waiting_on) { who = personaFor(c, v.waiting_on); text = t(who ? "Switch to that person to carry the case on." : "This step belongs to someone without a demo login."); }
  else text = t("The system is working on this case. It will move on by itself in a moment.");
  return { text, who };
}
const personName = (id) => { const p = (state.personas || []).find((x) => x.id === id); return p ? shortName(p.name) : id; };
const switchButton = ({ who }) => (who && who.id !== state.user.id
  ? h("button", { class: "rl-btn primary block", onclick: () => switchTo(who.id) }, `Sign in as ${shortName(who.name)}`) : null);

// ---------------------------------------------------------------- the watchdog (officer's button)

// ---------------------------------------------------------------- availability across facilities (FR-RPT-03)
const STATUS_CHIP = { out: "critical", critical: "critical", high: "high", medium: "medium", ok: "state-resolved", no_data: "" };
async function renderAvailability(app) {
  const meds = Object.values(state.medicines);
  const saved = localStorage.getItem("avail_med");
  const pick = h("select", { "aria-label": "Medicine", onchange: () => { localStorage.setItem("avail_med", pick.value); render(); } },
    meds.map((m) => h("option", { value: m.id, selected: m.id === (saved && state.medicines[saved] ? saved : meds[0].id) }, `${m.name} ${m.strength}`)));
  const medId = pick.value;
  const [data, live] = await Promise.all([api("/availability?medicine_id=" + encodeURIComponent(medId)), api("/cases?live=true")]);
  const needing = new Map(live.filter((v) => v.case.medicine_id === medId).map((v) => [v.case.recipient_id, v.case.case_id]));
  const rows = data.rows.map((r) => {
    const stale = r.reading_age_days != null && r.reading_age_days > 7;
    return h("tr", { class: needing.has(r.facility_id) ? "needs" : "" },
      h("td", {}, h("strong", {}, fname(r.facility_id)), needing.has(r.facility_id) ? h("div", {}, h("a", { href: "#", onclick: (e) => { e.preventDefault(); go("cases", needing.get(r.facility_id)); } }, "open case →")) : null),
      h("td", {}, human(r.facility_type)), h("td", { class: "num" }, nf(r.usable_qty)), h("td", { class: "num" }, nf(r.committed_qty)), h("td", { class: "num" }, nf(r.protected_qty)),
      h("td", { class: "num" }, h("strong", {}, nf(r.transferable_qty))),
      h("td", { class: "num" }, r.cover_days == null ? "—" : r.cover_days.toFixed(1) + " d"),
      h("td", {}, r.reading_age_days == null ? "—" : h("span", { class: "chip " + (stale ? "high" : "") }, r.reading_age_days.toFixed(0) + " d" + (stale ? " · stale" : ""))),
      h("td", {}, h("span", { class: "chip " + (STATUS_CHIP[r.status] || "") }, r.status === "ok" ? "OK" : human(r.status))));
  });
  app.replaceChildren(pageHead(t("Availability"), "Where one medicine is across the district, on the same rules the planner uses. “Can give” is what a facility could send today and still keep its own safety level.", pick),
    h("div", { class: "rl-panel table-scroll" }, h("table", { class: "avail" }, h("thead", {}, h("tr", {}, ["Facility", "Type", "Usable", "Reserved", "Kept for own use", "Can give", "Cover", "Reading", "Status"]
      .map((x, i) => h("th", { class: i >= 2 && i <= 6 && i !== 7 ? "num" : "" }, x)))), h("tbody", {}, rows))),
    h("p", { class: "tiny muted" }, `As of ${when(data.as_of)}. Usable excludes quarantined and near-expiry batches.`));
}

// ---------------------------------------------------------------- the recurring-shortage report
async function renderReports(app) {
  const days = parseInt(localStorage.getItem("report_days") || "90", 10);
  const r = await api("/reports/recurring?days=" + days);
  const sel = h("select", { "aria-label": "Window", onchange: () => { localStorage.setItem("report_days", sel.value); render(); } },
    [30, 90, 365].map((d) => h("option", { value: d, selected: d === days }, `Last ${d} days`)));
  const kpi = (v, l, cls = "") => h("div", { class: "rl-stat " + (cls === "bad" ? "alert" : cls === "ok" ? "good" : "") }, h("div", { class: "v" }, v == null ? "—" : String(v)), h("div", { class: "l" }, t(l)));
  const hrs = (x) => (x == null ? null : x < 48 ? x.toFixed(1) + " h" : (x / 24).toFixed(1) + " d");
  const bars = (obj, label) => { const entries = Object.entries(obj).slice(0, 6), max = Math.max(1, ...entries.map(([, n]) => n));
    return entries.length ? h("div", { class: "rl-bars wide" }, entries.map(([k, n]) => h("div", { class: "rl-bar" }, h("span", {}, label(k)), h("div", { class: "rl-bar-track", role: "img", "aria-label": `${label(k)}: ${n}` }, h("div", { class: "rl-bar-fill brand", style: `width:${(n / max) * 100}%` })), h("b", { class: "num" }, String(n))))) : h("p", { class: "rl-muted rl-sm" }, t("No data in this window.")); };
  const rec = r.recurring.map((x) => h("tr", {}, h("td", {}, h("strong", {}, fname(x.recipient_id))), h("td", {}, mname(x.medicine_id)), h("td", { class: "num" }, String(x.cases)), h("td", { class: "num" }, String(x.live)),
    h("td", {}, Object.entries(x.causes).map(([k, n]) => h("span", { class: "chip", style: "margin-right:4px" }, `${human(k)} ×${n}`))),
    h("td", { class: "num" }, String(x.rejections)), h("td", { class: "num" }, String(x.short_receipts)), h("td", { class: "num" }, nf(x.units_received))));
  app.replaceChildren(pageHead(t("Reports"), t("Where shortages keep coming back, and how the district handled them. Counts and medians of recorded events; nothing is estimated."),
    h("div", { class: "rl-row" }, sel, h("button", { type: "button", class: "rl-btn", onclick: () => window.print() }, t("Print")))),
    h("div", { class: "rl-tiles auto" }, kpi(r.total, "cases opened"), kpi(r.resolved, "resolved", "ok"), kpi(r.live, "still open"), kpi(r.overdue_now, "overdue now", r.overdue_now ? "bad" : "ok"),
      kpi(hrs(r.median_hours_to_approval), "median time to approval"), kpi(hrs(r.median_hours_to_resolution), "median time to resolution"),
      kpi(r.rejections, "plans rejected"), kpi(r.short_receipts, "short deliveries"), kpi(r.transport_problems, "transport or stock problems"), kpi(r.reminders, "reminders sent")),
    h("div", { class: "rl-panel", style: "overflow-x:auto" }, h("div", { class: "rl-panel-head" }, h("h2", {}, "Shortages that keep coming back"), h("span", { class: "tiny muted" }, "same facility and medicine, two or more cases")),
      rec.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Facility", "Medicine", "Cases", "Open", "Causes found", "Rejected", "Short", "Units received"].map((x, i) => h("th", { class: i === 2 || i === 3 || i >= 5 ? "num" : "" }, x)))), h("tbody", {}, rec))
        : h("p", { class: "muted small" }, "No repeat shortages in this window.")),
    h("div", { class: "rl-three" },
      h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("Causes found"))), bars(r.causes, human)),
      h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("By medicine"))), bars(r.by_medicine, mname)),
      h("div", { class: "rl-panel" }, h("div", { class: "rl-panel-head" }, h("h2", {}, t("By facility"))), bars(r.by_facility, fname))),
    h("p", { class: "rl-sm rl-muted" }, `${when(r.since)} ${t("to")} ${when(r.until)}.`));
}

render();
