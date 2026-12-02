// Autobid Fill - job sites that need an account before you can apply (Workday first, iCIMS-like too).
// state(): which page this is (job page, "Start Your Application" dialog, create account, sign in,
//          "Autofill with Resume", application form, review) ; act(): one step on it.
(function () {
  "use strict";
  const AB = () => window.AutobidForm;
  const norm = (s) => String(s == null ? "" : s).replace(/\s+/g, " ").trim();
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const vis = (el) => !!el && AB().visible(el);
  const txt = (el) => norm(el && (el.innerText || el.textContent) || el && el.getAttribute && (el.getAttribute("aria-label") || el.value) || "");
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const auto = (id) => $$(`[data-automation-id="${id}"]`).filter(vis)[0] || null;

  const CLICKABLE = 'button, a, [role="button"], input[type="submit"], input[type="button"]';
  function byText(rx, root) {
    return $$(CLICKABLE, root).filter(vis).find((b) => rx.test(txt(b) || norm(b.value) || norm(b.getAttribute("aria-label")))) || null;
  }

  // Workday puts an invisible "click_filter" over its buttons: that is what takes the click
  let lastRect = null;
  function press(el) {
    if (!el) return false;
    let target = el;
    const cf = el.parentElement && el.parentElement.querySelector('[data-automation-id="click_filter"]');
    if (cf && vis(cf)) target = cf;
    target.scrollIntoView({ block: "center" });
    const r = target.getBoundingClientRect();
    lastRect = { x: r.left, y: r.top, w: r.width, h: r.height, vw: window.innerWidth, vh: window.innerHeight,
                 dpr: window.devicePixelRatio || 1 };
    AB().fire(target);
    if (target.tagName === "A" || target.tagName === "BUTTON") {
      // some pages only react to the element's own click()
      setTimeout(() => { if (document.contains(target) && vis(target) && stage() === "job") target.click(); }, 1200);
    }
    return true;
  }

  function site() {
    const h = location.hostname;
    if (/myworkdayjobs\.com|myworkday\.com|workday\.com/i.test(h) || document.querySelector("[data-automation-id]") &&
        document.querySelector('[data-automation-id="adventureButton"], [data-automation-id="progressBar"], [data-automation-id="signInSubmitButton"], [data-automation-id="createAccountSubmitButton"]')) return "workday";
    if (/icims\.com/i.test(h) || document.querySelector('#icims_content_iframe, body[class*="iCIMS_"], [class*="iCIMS_MainWrapper"], .iCIMS_ApplyOnlineButton, [class^="iCIMS_"]')) return "icims";
    return "";
  }

  const VERIFY_MSG = /(verify your (account|email)|verification (e-?mail|link)|(we('| ha)ve|has been) sent (you )?(an? )?(e-?mail|link|verification)|check your (e-?mail|inbox)|activate your account|account (is )?not (yet )?(verified|activated)|confirm your (e-?mail|account))/i;

  function pwInputs() { return $$('input[type="password"]').filter(vis); }

  // "Enter the code we emailed you": one code box, or one box per digit
  const CODE_LABEL = /(verification|security|confirmation|access|one[- ]?time|sign[- ]?in|login|email(ed)?|6[- ]?digit|8[- ]?digit|otp|pass) ?code|\botp\b|passcode|\bcode\b(?!.*(zip|postal|promo|referral|coupon|discount|country|area|source|job|requisition|employee))/i;
  const NOT_CODE = /zip|postal|promo|referral|coupon|discount|country|area code|dial|phone|source|requisition|job code|employee|tax|sort code|swift|routing/i;
  function codeBoxes() {
    const inputs = $$('input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=password]):not([type=email])').filter(vis);
    const split = inputs.filter((i) => i.maxLength === 1 || i.getAttribute("maxlength") === "1");
    if (split.length >= 4) {                       // 4-8 boxes side by side, one per digit
      const parent = split[0].parentElement && split[0].parentElement.parentElement;
      const group = split.filter((i) => parent && parent.contains(i));
      if (group.length >= 4 && group.length <= 8) return { split: group };
    }
    if (inputs.length > 6) return null;           // a whole form with a code field: the form step answers it
    for (const i of inputs) {
      const lab = [AB().labelFor(i), i.placeholder, i.name, i.id, i.getAttribute("aria-label"), i.getAttribute("autocomplete")].join(" ");
      if (/one-time-code/i.test(i.getAttribute("autocomplete") || "")) return { single: i };
      if (CODE_LABEL.test(lab) && !NOT_CODE.test(lab)) {
        if (inputs.length <= 4 || /verif|security|one[- ]?time|otp|passcode|confirmation code/i.test(lab)) return { single: i };
      }
    }
    return null;
  }
  const SEND_CODE = /^(send|email|resend|get|request)( me)?( a| the| new| my)*( verification| security| sign[- ]?in| one[- ]?time)? ?(code|otp|passcode)\b|^(send|email) (me )?(a )?code$|^(resend|send again|re-send)$|^resend (the |a )?(new )?(code|email|link)\b|didn'?t (get|receive) (it|a code)\?? ?resend/i;

  function accountHeading() {
    return $$('h1, h2, h3, [data-automation-id="authViewTitle"], [role="heading"]').filter(vis).map(txt).join(" | ");
  }

  const APPLY_RX = /^(apply|apply now|apply online|apply for this job|apply for this job online|apply to (this )?job|apply for (this )?position|i'?m interested|start (your )?application|begin application)$/i;
  // "Apply for this job online" buttons often carry more text (an icon, "opens in a new window" ...)
  const APPLY_LOOSE = /^\s*(apply|apply now|apply online|apply for (this|the) (job|position|role)( online)?|apply to (this )?job)\b/i;
  const NOT_APPLY = /\bwith\b|linkedin|indeed|google|seek|later|filter|applied|status|withdraw|save/i;
  function applyText(b) {
    return [txt(b), norm(b.getAttribute("title")), norm(b.getAttribute("aria-label")), norm(b.value)].filter(Boolean);
  }
  function applyButton() {
    const wd = auto("adventureButton");
    if (wd) return wd;
    const els = $$('a, button, [role="button"], input[type="submit"], input[type="button"]').filter(vis);
    return els.find((b) => /iCIMS_ApplyOnlineButton|ApplyOnline/i.test(String(b.className || "") + " " + (b.id || ""))) ||
           els.find((b) => applyText(b).some((t) => APPLY_RX.test(t))) ||
           els.find((b) => applyText(b).some((t) => APPLY_LOOSE.test(t) && t.length <= 80 && !NOT_APPLY.test(t))) || null;
  }
  function textInputs() {
    return $$('input:not([type]), input[type="text"], input[type="email"], input[type="tel"], input[type="number"], select, textarea')
      .filter(vis);
  }
  function nextNear(el) {
    const rx = /^(next|continue|submit|log ?in|sign in|go|proceed|start|apply)$/i;
    for (let a = el && el.parentElement; a; a = a.parentElement) {
      const b = $$('button, input[type="submit"], input[type="button"], a[role="button"], [role="button"]', a)
        .filter(vis).find((x) => rx.test(txt(x) || norm(x.value)));
      if (b) return b;
    }
    return null;
  }
  // iCIMS (and others): a page that only asks for your email, then "Next"
  function emailOnly() {
    const e = emailInput();
    if (!e || pwInputs().length) return null;
    const others = textInputs().filter((i) => i !== e);
    if (others.length > 1) return null;
    return nextNear(e) ? e : null;
  }

  // other job sites: which button belongs to the password box - "Create account / Sign up" or "Sign in"
  const CREATE_RX = /^(create (my |an |your )?account|create profile|sign ?up|register|join( now)?|get started|continue to create account)$/i;
  const LOGIN_RX = /^(sign ?in|log ?in|login|continue|next|submit)$/i;
  function actionNear(pw) {
    for (let a = pw && pw.parentElement; a && a !== document.body; a = a.parentElement) {
      const btns = $$('button, input[type="submit"], input[type="button"], [role="button"]', a).filter(vis);
      const c = btns.find((b) => CREATE_RX.test(txt(b) || norm(b.value)));
      const l = btns.find((b) => LOGIN_RX.test(txt(b) || norm(b.value)));
      if (c || l) return c && (!l || (c.compareDocumentPosition(l) & Node.DOCUMENT_POSITION_FOLLOWING)) ? "create" : (l ? "login" : "create");
    }
    return "";
  }

  function stage() {
    if (codeBoxes() && !pwInputs().length) return "verify_code";
    if (site() === "icims") return icimsStage();
    const pw = pwInputs();
    const head = accountHeading();
    if (site() !== "workday" && pw.length === 1 &&
        (/(^|\| )(create (an |your )?account|sign ?up|register|join|new (user|candidate))/i.test(head) || actionNear(pw[0]) === "create"))
      return "create_account";                              // a sign-up page with one password box
    // "Sign in with Google / LinkedIn / … OR Sign in with email": Workday keeps this choice in the SAME
    // container as its sign-in form, so it must be recognised before the sign-in form is
    if (!pw.length && emailChoice() && !emailInput()) return "sign_in_options";
    // account pages first - Workday shows them INSIDE the apply page (progress bar and all)
    if (pw.length >= 2 || auto("verifyPassword") || auto("createAccountSubmitButton") ||
        (/(^|\| )create account( \||$)/i.test(head) && (pw.length || emailInput()))) return "create_account";
    if (pw.length === 1 || auto("signInSubmitButton") || (auto("signInContent") && (emailInput() || pw.length)) ||
        (/(^|\| )sign in( \||$)/i.test(head) && emailInput())) return "sign_in";
    if (emailChoice()) return "sign_in_options";          // "Sign in with Google / … / Sign in with email"
    if (site() !== "workday" && emailOnly()) return "email_entry";
    if (auto("loadingSpinner") || $$('[data-automation-id*="loading" i], [aria-busy="true"]').filter(vis).length) return "loading";
    if (auto("autofillWithResume") || auto("applyManually") || byText(/^autofill with r[eé]sum[eé]$/i)) {
      // the dialog / chooser - not the "Autofill with Resume" PAGE (that one has a file field)
      if (!document.querySelector('input[type="file"]')) return "start_dialog";
    }
    const step = activeStep();
    const file = $$('input[type="file"]').length > 0;
    if (file && /autofill|r[eé]sum[eé]|upload/i.test(step + " " + heading())) return "autofill_resume";
    if (/review/i.test(step)) return "review";
    const inputs = $$("input:not([type=hidden]):not([type=search]):not([type=file]), select, textarea, button[aria-haspopup=listbox]").filter(vis).length;
    if ((auto("progressBar") || step) && inputs) return "form";
    if (auto("progressBar") || step) return "loading";             // bar shown, page still building
    if (applyButton() && textInputs().length <= 2) return "job";
    return site() === "workday" ? "unknown" : (inputs ? "form" : "unknown");
  }

  function emailChoice() {
    return auto("SignInWithEmailButton") || auto("signInWithEmailButton") ||
      byText(/^(sign in|log in|continue|sign up|create account) with e-?mail( address)?$/i) || byText(/^use (your )?e-?mail( address)?$/i);
  }

  // iCIMS: job page (Apply) -> Email page (Next) -> application form. No accounts, no sign-in.
  function icimsStage() {
    if (emailOnly()) return "email_entry";
    const inputs = textInputs().length + $$('input[type="radio"], input[type="checkbox"], input[type="file"]').filter((x) => vis(x) || vis(x.closest("label"))).length;
    if (applyButton() && textInputs().length <= 4) return "job";
    if ($$('[class*="loading" i], [aria-busy="true"]').filter(vis).length && !inputs) return "loading";
    return inputs ? "form" : "unknown";
  }

  function activeStep() {
    const a = auto("progressBarActiveStep") || $$('[aria-current="step"], [data-automation-id="progressBar"] [aria-current]').filter(vis)[0];
    return a ? txt(a) : "";
  }
  function heading() {
    const h = $$("h1, h2, h3").filter(vis)[0];
    return h ? txt(h) : "";
  }

  function state() {
    const body = norm(document.body ? document.body.innerText : "").slice(0, 20000);
    const nb = AB().nextButton();
    return {
      site: site(), stage: stage(), step: activeStep(), heading: heading(), url: location.href,
      top: window === window.top, inputs: textInputs().length + $$('input[type="file"]').length,
      verifyMsg: VERIFY_MSG.test(body), errors: AB().pageErrors(),
      codeInput: !!codeBoxes(), sendCode: !!byText(SEND_CODE),
      hasResumeInput: !!AB().findResumeInput(), hasNext: !!nb.next, hasSubmit: !!nb.submit,
      passwords: pwInputs().length, accountHeading: accountHeading().slice(0, 200),
      signInLink: !!(auto("signInLink") || byText(/^(sign ?in|log ?in|login)$/i)),
      createLink: !!(auto("createAccountLink") || (pwInputs().length === 1 &&
                     byText(/^(create (an |your |new )?account|sign ?up|register|join( now)?|new user\??)$/i))),
    };
  }

  function emailInput() {
    return auto("email") || $$('input[type="email"]').filter(vis)[0] ||
      $$("input").filter(vis).find((i) => /e-?mail|user ?name/i.test(AB().labelFor(i) + " " + (i.name || "") + " " + (i.id || ""))) || null;
  }

  // the button of the box that holds the password field (not a "Sign In" link in the page header)
  function submitNear(pw, rx, id) {
    const byId = auto(id);
    if (byId) return byId;
    for (let a = pw && pw.parentElement; a; a = a.parentElement) {
      const b = byText(rx, a);
      if (b) return b;
    }
    return byText(rx);
  }

  async function typeSure(el, value) {                 // type, leave the field, check it kept the value
    for (let i = 0; i < 3; i++) {
      el.scrollIntoView({ block: "center" });
      AB().fire(el);
      AB().type(el, value);
      el.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
      el.dispatchEvent(new FocusEvent("blur"));
      await sleep(250);
      if (el.value === value) return true;
    }
    return el.value === value;
  }

  async function fillAccount(email, password, both) {
    for (let i = 0; i < 20 && !(emailInput() && pwInputs().length); i++) await sleep(250);   // still building
    const e = emailInput();
    if (!e) throw new Error("no email field on this page");
    if (!(await typeSure(e, email))) throw new Error("the email field did not take the text");
    const pw = pwInputs();
    if (!pw.length) throw new Error("no password field on this page");
    if (!(await typeSure(pw[0], password))) throw new Error("the password field did not take the text");
    if (both && pw[1] && !(await typeSure(pw[1], password))) throw new Error("the verify-password field did not take the text");
    await sleep(200);
    return pw[0];
  }

  async function act(cmd) {
    lastRect = null;
    const r = await act1(cmd);
    if (r && lastRect && !r.rect) r.rect = lastRect;
    return r;
  }

  async function act1(cmd) {
    const a = cmd.do;
    if (a === "state") return state();
    if (a === "exp") return expAct(cmd);
    if (a === "next") {                                    // Continue / Save and Continue (never Submit)
      const nb = AB().nextButton();
      if (!nb.next) return { clicked: "", final: !!nb.submit };
      const label = txt(nb.next);
      press(nb.next);
      return { clicked: label };
    }
    if (a === "click_apply") {
      const b = applyButton();
      if (!b) throw new Error("no Apply button on this page");
      const label = applyText(b)[0] || "Apply";
      const href = b.tagName === "A" ? b.href : "";
      if (site() !== "workday" && /^https?:|^file:/i.test(href) && !/^javascript:|^#/i.test(b.getAttribute("href") || "") &&
          (site() === "icims" || /_blank|_new/i.test(b.getAttribute("target") || ""))) {
        // iCIMS opens the application in a NEW window, which Chrome blocks for clicks made by a script:
        // open the link right here instead (inside the iCIMS frame)
        b.scrollIntoView({ block: "center" });
        const r = b.getBoundingClientRect();
        lastRect = { x: r.left, y: r.top, w: r.width, h: r.height, vw: window.innerWidth, vh: window.innerHeight,
                     dpr: window.devicePixelRatio || 1 };
        setTimeout(() => { location.href = href; }, 300);
        return { clicked: label, opened: href };
      }
      press(b);
      return { clicked: label };
    }
    if (a === "choose") {
      const which = cmd.which || "autofill";
      const b = which === "manual" ? (auto("applyManually") || byText(/^apply manually$/i))
        : which === "last" ? (auto("useMyLastApplication") || byText(/^use my last application$/i))
        : (auto("autofillWithResume") || byText(/^autofill with r[eé]sum[eé]$/i));
      if (!press(b)) throw new Error(`no "${which}" button in the dialog`);
      return { clicked: txt(b) };
    }
    if (a === "create_account") {
      const pw = await fillAccount(cmd.email, cmd.password, true);
      for (const c of $$('input[type="checkbox"]').filter((x) => vis(x) || vis(x.closest("label")))) {
        if (!c.checked) { (vis(c) ? c : c.closest("label")).click(); await sleep(100); }   // "I agree" boxes
      }
      const b = submitNear(pw, /^create account$|^register$|^sign up$/i, "createAccountSubmitButton");
      if (!press(b)) throw new Error("no Create Account button");
      return { clicked: txt(b) || "Create Account" };
    }
    if (a === "sign_in") {
      const pw = await fillAccount(cmd.email, cmd.password, false);
      const b = submitNear(pw, /^(sign ?in|log ?in|login|continue|next|submit)$/i, "signInSubmitButton");
      if (!press(b)) throw new Error("no Sign In button");
      return { clicked: txt(b) || "Sign In" };
    }
    if (a === "go_sign_in") {
      const b = auto("signInLink") || byText(/^(sign ?in|log ?in|login|sign in here|log in here)$/i);
      if (!press(b)) throw new Error("no Sign In link");
      return { clicked: txt(b) };
    }
    if (a === "email_next") {                            // iCIMS: Email -> (accept privacy) -> Next
      const e = emailOnly() || emailInput();
      if (!e) throw new Error("no email field on this page");
      if (!(await typeSure(e, cmd.email))) throw new Error("the email field did not take the text");
      for (const c of $$('input[type="checkbox"]').filter((x) => vis(x) || vis(x.closest("label")))) {
        const t = AB().labelFor(c) + " " + txt(c.closest("label") || c.parentElement);
        if (!c.checked && /privacy|agree|accept|consent|terms|acknowledge|read/i.test(t)) {
          (vis(c) ? c : c.closest("label")).click();
          await sleep(100);
        }
      }
      const b = nextNear(e);
      if (!press(b)) throw new Error("no Next button next to the email field");
      return { clicked: txt(b) || norm(b.value) || "Next" };
    }
    if (a === "press_create") {                         // other sites: Autobid filled the sign-up form
      const pw = pwInputs()[0];
      const b = auto("createAccountSubmitButton") || submitNear(pw, CREATE_RX, "createAccountSubmitButton") ||
                (pw && submitNear(pw, /^(continue|next|submit)$/i, ""));
      if (!press(b)) throw new Error("no Create Account / Sign Up button");
      return { clicked: txt(b) || norm(b.value) || "Create Account" };
    }
    if (a === "use_email") {
      const b = emailChoice();
      if (!press(b)) throw new Error("no Sign in with email button");
      return { clicked: txt(b) };
    }
    if (a === "go_create_account") {
      const b = auto("createAccountLink") || byText(/^(create (an |your |new )?account|sign ?up|register|join( now)?|new user\??)$/i);
      if (!press(b)) throw new Error("no Create Account link");
      return { clicked: txt(b) };
    }
    if (a === "send_code") {                            // "Send me a code" / "Email me a code"
      const b = byText(SEND_CODE);
      if (!b) throw new Error("no Send code button");
      press(b);
      return { clicked: txt(b).slice(0, 40), rect: lastRect };
    }
    if (a === "enter_code") {                           // the emailed code -> its box(es) -> Verify / Continue
      const boxes = codeBoxes();
      if (!boxes) throw new Error("no code box on this page");
      const code = String(cmd.code || "");
      if (boxes.split) {
        const chars = code.replace(/\s/g, "").split("");
        for (let k = 0; k < boxes.split.length && k < chars.length; k++) {
          boxes.split[k].focus();
          AB().type(boxes.split[k], chars[k]);
          await sleep(60);
        }
      } else {
        boxes.single.focus();
        AB().type(boxes.single, code);
      }
      await sleep(500);
      const first = boxes.split ? boxes.split[0] : boxes.single;
      const form = first.closest("form, [role=dialog], [data-automation-id], section, main") || document;
      const go = /^(verify|verify (code|email|account)|submit|continue|next|confirm|sign ?in|log ?in|done|ok|activate|validate)\b/i;
      const b = byText(go, form) || byText(go);
      if (b && !b.disabled) press(b);
      else if (first.form) { try { first.form.requestSubmit(); } catch (e) { /* none */ } }
      return { entered: code.length, clicked: b ? txt(b).slice(0, 40) : "", rect: lastRect };
    }
    if (a === "goto") {
      if (!/^https:\/\//i.test(cmd.url || "")) throw new Error("not a web link");
      // verification links are often single-use: never open the same one twice (the command can reach
      // the newly loaded page again before Autobid has seen the answer)
      let last = {};
      try { last = JSON.parse(sessionStorage.getItem("autobidGoto") || "{}"); } catch (e) { /* ignore */ }
      if (last.url === cmd.url && Date.now() - (last.t || 0) < 120000) return { going: cmd.url, already: true };
      try { sessionStorage.setItem("autobidGoto", JSON.stringify({ url: cmd.url, t: Date.now() })); } catch (e) { /* ignore */ }
      setTimeout(() => { location.href = cmd.url; }, 300);       // answer first, then leave the page
      return { going: cmd.url };
    }
    throw new Error("unknown action " + a);
  }

  // ------------------------------------------------------------ Workday "My Experience": Work Experience
  const SECTION_RX = /^(work experience|education|certifications?|languages?|skills|websites?|social network urls|resume\/?cv|licen[sc]es?( (and|&) certifications?)?|training|volunteer( experience)?|military service|references?)$/i;
  const WE_BLOCK_RX = /^work experience\s*\d+$/i;
  function headingEls() {
    return $$('h1, h2, h3, h4, h5, h6, [role="heading"], legend, [data-automation-id*="Heading" i], div, span, label, p')
      .filter((e) => vis(e) && e.children.length <= 2 && txt(e).length <= 40 &&
                     (SECTION_RX.test(txt(e)) || WE_BLOCK_RX.test(txt(e))) &&
                     !Array.from(e.children).some((c) => txt(c) === txt(e)));   // the innermost element only
  }
  const after = (a, b) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);   // b after a
  function weSection() {
    const hs = headingEls();
    const start = hs.find((h) => /^work experience$/i.test(txt(h)));
    if (!start) return null;
    const end = hs.find((h) => after(start, h) && SECTION_RX.test(txt(h)) && !/^work experience$/i.test(txt(h)));
    const inside = (el) => after(start, el) && (!end || after(el, end));
    const blocks = hs.filter((h) => WE_BLOCK_RX.test(txt(h)) && inside(h));
    return { start, end, inside, blocks };
  }
  function weButtons(sec, rx) {
    return $$('button, [role="button"], a').filter((b) => vis(b) && sec.inside(b) && rx.test(txt(b) || norm(b.getAttribute("aria-label"))));
  }
  function blockRange(sec, i) {
    const from = sec.blocks[i], to = sec.blocks[i + 1] || sec.end;
    return (el) => after(from, el) && (!to || after(el, to));
  }
  function inBlock(sec, i, sel) {
    const r = blockRange(sec, i);
    return $$(sel).filter((e) => r(e));
  }
  function expInfo() {
    const sec = weSection();
    if (!sec) return null;
    return { blocks: sec.blocks.length, add: weButtons(sec, /^add$/i).length > 0, addAnother: weButtons(sec, /^add another$/i).length > 0 };
  }
  function keyJob(el, text) {
    el.scrollIntoView({ block: "center" });
    const r = el.getBoundingClientRect();
    return { rect: { x: r.left, y: r.top, w: r.width, h: r.height, vw: window.innerWidth, vh: window.innerHeight,
                     dpr: window.devicePixelRatio || 1 }, text };
  }
  async function fillDate(group, mmYYYY) {            // Workday MM / YYYY sections (or one MM/YYYY box)
    const [m, y] = String(mmYYYY || "").split("/");
    if (!m || !y) return null;
    const mm = group.find((e) => /Month/.test(e.dataset.automationId || "")), yy = group.find((e) => /Year/.test(e.dataset.automationId || ""));
    if (mm && yy) {
      for (const [el, v] of [[mm, m], [yy, y]]) { AB().fire(el); AB().type(el, v); await sleep(120); }
      await sleep(250);
      const ok = (mm.value || mm.getAttribute("aria-valuetext") || "").replace(/\D/g, "") * 1 === m * 1 &&
                 (yy.value || yy.getAttribute("aria-valuetext") || "").replace(/\D/g, "") === y;
      return ok ? null : keyJob(mm, m + y);           // only real key presses work: Autobid types it
    }
    const box = group[0];
    if (!box) return null;
    AB().type(box, `${m}/${y}`);
    await sleep(150);
    return box.value.replace(/\D/g, "") === m + y ? null : keyJob(box, m + y);
  }
  function dateGroupsOf(sec, i) {
    const dates = inBlock(sec, i, '[data-automation-id^="dateSection"][data-automation-id$="-input"], input[placeholder*="MM" i]')
      .filter((e) => vis(e) || vis(e.parentElement));
    const groups = [];
    for (const e of dates) {
      const box = e.closest('[data-automation-id="dateInputWrapper"], [data-automation-id^="formField"]') || e.parentElement;
      let g = groups.find((x) => x.box === box);
      if (!g) groups.push(g = { box, els: [] });
      g.els.push(e);
    }
    return groups;
  }

  async function expAct(cmd) {
    const op = cmd.op;
    let sec = weSection();
    if (!sec) throw new Error("no Work Experience section on this page");
    if (op === "info") return expInfo();
    const confirmDialog = async () => {
      const conf = $$('[role="dialog"] button, [role="alertdialog"] button, [data-automation-id*="Dialog" i] button').filter(vis)
        .find((b) => /^(delete|ok|yes|confirm|remove|continue)$/i.test(txt(b)));
      if (conf) { press(conf); await sleep(600); }
      return !!conf;
    };
    const gone = async (before, ms) => {             // wait until the entry really disappeared
      for (let t = 0; t < ms; t += 200) {
        await sleep(200);
        const s2 = weSection();
        if (!s2 || s2.blocks.length < before) return true;
      }
      return false;
    };
    if (op === "confirm") { const c = await confirmDialog(); sec = weSection(); return { confirmed: c, left: sec ? sec.blocks.length : 0 }; }
    if (op === "delete_one") {                          // delete the first block; the caller repeats
      if (!sec.blocks.length) return { deleted: 0, left: 0 };
      const before = sec.blocks.length;
      const del = inBlock(sec, 0, 'button, [role="button"], a').find((b) => vis(b) &&
        (/^delete$/i.test(txt(b)) || /delete|remove/i.test(b.getAttribute("aria-label") || "") ||
         /delete/i.test(b.dataset.automationId || "")));
      if (!del) throw new Error("no Delete button in Work Experience 1");
      press(del);
      await sleep(500);
      await confirmDialog();
      if (!(await gone(before, 2500))) {               // the page ignored that click: the element's own click()
        try { del.click(); } catch (e) { /* gone */ }
        await sleep(400);
        await confirmDialog();
      }
      if (!(await gone(before, 2500))) {               // still there: the desktop app clicks with the real mouse
        const s3 = weSection();
        const d3 = s3 && inBlock(s3, 0, 'button, [role="button"], a').find((b) => vis(b) &&
          (/^delete$/i.test(txt(b)) || /delete|remove/i.test(b.getAttribute("aria-label") || "") || /delete/i.test(b.dataset.automationId || "")));
        return { deleted: 0, left: s3 ? s3.blocks.length : 0, ...(d3 ? keyJob(d3, "") : {}) };
      }
      sec = weSection();
      return { deleted: 1, left: sec ? sec.blocks.length : 0 };
    }
    if (op === "add") {                                 // "Add" (no job yet) or "Add Another"
      const before = sec.blocks.length;
      const b = weButtons(sec, /^add another$/i)[0] || weButtons(sec, /^add$/i)[0];
      if (!b) throw new Error("no Add / Add Another button in Work Experience");
      press(b);
      for (let i = 0; i < 20; i++) { await sleep(200); sec = weSection(); if (sec && sec.blocks.length > before) break; }
      return { blocks: sec ? sec.blocks.length : 0, clicked: txt(b) };
    }
    if (op === "keyrect") {                             // where to click (measured NOW - the page may have scrolled)
      const g = dateGroupsOf(sec, cmd.index)[cmd.which];
      if (!g) throw new Error("date box not found");
      const first = g.els.find((e) => /Month/.test(e.dataset.automationId || "")) || g.els[0];
      AB().type(first, "");                            // empty the box first, then the real keys go in
      return keyJob(first, cmd.text);
    }
    if (op === "fill") {                                // fill Work Experience <index+1>
      const i = cmd.index, d = cmd.job || {};
      if (!sec.blocks[i]) throw new Error(`Work Experience ${i + 1} is not on the page`);
      const fields = inBlock(sec, i, "input, textarea").filter((e) => vis(e) || (e.type === "checkbox" && vis(e.closest("label") || e.parentElement)));
      const lab = (e) => AB().labelFor(e) + " " + (e.dataset.automationId || "") + " " + (e.name || "") + " " + (e.id || "");
      const text = (rx) => fields.find((e) => (e.tagName === "TEXTAREA" || /^(text|)$/.test(e.type || "")) &&
                                             !/date(Section)?/i.test(e.dataset.automationId || "") && rx.test(lab(e)));
      const done = [], keys = [];
      const put = async (el, v, name) => { if (el && v) { el.scrollIntoView({ block: "center" }); AB().type(el, v);
        el.dispatchEvent(new FocusEvent("focusout", { bubbles: true })); await sleep(150); done.push(name); } };
      await put(text(/job ?title|^\s*title|position/i), d.title, "Job Title");
      await put(text(/company|employer|organi[sz]ation/i), d.company, "Company");
      await put(text(/location|city/i), d.location, "Location");
      const cur = fields.find((e) => e.type === "checkbox" && /current|present|work here/i.test(lab(e)));
      if (cur && !!cur.checked !== !!d.current) { (vis(cur) ? cur : (cur.closest("label") || cur.parentElement)).click(); await sleep(400); done.push("I currently work here"); }
      // dates: the From / To groups of this block (re-read: "currently work here" hides To)
      sec = weSection();
      const groups = dateGroupsOf(sec, i);
      if (groups[0] && d.start) { const k = await fillDate(groups[0].els, d.start); if (k) keys.push({ which: 0, text: k.text, label: "From" }); else done.push("From"); }
      if (groups[1] && d.end && !d.current) { const k = await fillDate(groups[1].els, d.end); if (k) keys.push({ which: 1, text: k.text, label: "To" }); else done.push("To"); }
      const desc = fields.find((e) => e.tagName === "TEXTAREA" && /description|responsib|summary|detail/i.test(lab(e))) ||
                   fields.find((e) => e.tagName === "TEXTAREA");
      await put(desc, d.description, "Role Description");
      return { filled: done, keyboard: keys };
    }
    throw new Error("unknown work experience step " + op);
  }

  window.AutobidSite = { state, act, site, expInfo };
})();
