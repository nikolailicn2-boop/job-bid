// Replicas of the application forms of Greenhouse (job-boards), Ashby and Workday, with the same
// markup patterns and the same awkward behaviour as the real ones:
//  * Greenhouse: react-select dropdowns whose menu is controlled by a wrapper and does NOT open for
//    synthetic clicks, hidden "required" proxy inputs, async Location (City), 8 security-code boxes
//  * Ashby: required star drawn by CSS (class _required_), Yes/No buttons, "Autofill from resume"
//    upload above the real resume field, search-as-you-type location
//  * Workday: "Select One" buttons with listboxes, a "prompt" (search + folders) for How did you hear,
//    labels with <abbr title="required">, multi-page with Save and Continue
import React, { Component, useState } from "react";
import { createRoot } from "react-dom/client";

const dump = (s) => <pre id="state">{JSON.stringify(s)}</pre>;

// ------------------------------------------------------------------ mini react-select (v5-like)
class Select extends Component {
  constructor(p) { super(p); this.state = { focused: false }; }
  getOptionLabel = (o) => o.label;
  selectOption = (o) => {                                   // same name + behaviour as react-select
    if (this.props.isMulti) {
      const cur = this.props.value || [];
      this.props.onChange(cur.some((x) => x.value === o.value) ? cur.filter((x) => x.value !== o.value) : [...cur, o]);
    } else this.props.onChange(o);
    this.props.onInputChange("", { action: "set-value" });
    this.props.onMenuClose();
  };
  onMenuOpen = () => this.props.onMenuOpen();
  onMenuClose = () => this.props.onMenuClose();
  render() {
    const p = this.props;
    const vals = p.isMulti ? (p.value || []) : (p.value ? [p.value] : []);
    return (
      <div className="select__container">
        <label id={`${p.inputId}-label`} htmlFor={p.inputId} className="label select__label">
          {p.label}{p.required && <span aria-hidden="true" className="required">*</span>}
        </label>
        <div className="select-shell">
          <div className="select__control" onMouseDown={(e) => { if (e.isTrusted) p.onMenuOpen(); }}>
            <div className="select__value-container">
              {!vals.length && !p.inputValue && <div className="select__placeholder">Select...</div>}
              {!p.isMulti && vals[0] && !p.inputValue && <div className="select__single-value">{vals[0].label}</div>}
              {p.isMulti && vals.map((v) => <div key={v.value} className="select__multi-value"><div className="select__multi-value__label">{v.label}</div></div>)}
              <div className="select__input-container">
                <input className="select__input" id={p.inputId} role="combobox" aria-expanded={p.menuIsOpen}
                  aria-haspopup="true" aria-autocomplete="list" aria-required={p.required ? "true" : "false"}
                  aria-labelledby={`${p.inputId}-label`} value={p.inputValue} autoComplete="off"
                  onChange={(e) => { if (e.nativeEvent.isTrusted) { p.onInputChange(e.target.value, { action: "input-change" }); } }}
                  style={{ width: 40 }} />
              </div>
            </div>
          </div>
          {p.menuIsOpen && <div className="select__menu"><div className="select__menu-list" role="listbox" id={`react-select-${p.inputId}-listbox`}>
            {p.options.map((o, i) => <div key={o.value} role="option" className="select__option" id={`react-select-${p.inputId}-option-${i}`}
              onClick={(e) => { if (e.isTrusted) this.selectOption(o); }}>{o.label}</div>)}
          </div></div>}
          {p.required && <input required tabIndex={-1} aria-hidden="true" className="select__required-input"
            value={vals.length ? "x" : ""} onChange={() => {}} style={{ opacity: 0, position: "absolute", width: "100%", height: 1 }} />}
        </div>
      </div>
    );
  }
}

// Greenhouse wraps react-select and controls menuIsOpen + (for location) async options
function GHSelect({ id, label, required, options, value, onChange, isMulti, loadOptions }) {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [opts, setOpts] = useState(options || []);
  const [loading, setLoading] = useState(false);
  const onInputChange = (v, meta) => {
    setInput(v);
    if (loadOptions && meta.action === "input-change") {
      setLoading(true);
      setTimeout(() => { setOpts(loadOptions(v)); setLoading(false); }, 400);
    }
  };
  return <Select inputId={id} label={label} required={required} options={opts} value={value} onChange={onChange}
    isMulti={isMulti} isLoading={loading} menuIsOpen={open} onMenuOpen={() => setOpen(true)} onMenuClose={() => setOpen(false)}
    inputValue={input} onInputChange={onInputChange} />;
}

const YN = [{ value: 1, label: "Yes" }, { value: 0, label: "No" }];
const CITIES = ["Austin, Minnesota, United States", "Austin, Texas, United States", "Boston, Massachusetts, United States"];
const COUNTRIES = ["Canada", "Mexico", "United Kingdom", "United States"].map((c, i) => ({ value: i, label: c }));

function Greenhouse() {
  const [s, setS] = useState({ first_name: "", last_name: "", email: "", phone: "", country: null, location: null,
    auth: null, sponsor: null, hear: [], gender: null, langs: [], linkedin: "", code: "", resume: "", found: null,
    submitted: false, askCode: false, school: null, degree: null, discipline: null, eduStart: "", eduEnd: "", eduEndMonth: null });
  const set = (k) => (v) => setS((p) => ({ ...p, [k]: v }));
  const text = (id, label, req, type = "text") => (
    <div className="field-wrapper">
      <label htmlFor={id} className="label">{label}{req && <span aria-hidden="true" className="required">*</span>}</label>
      <input id={id} type={type} className="input input__single-line" aria-required={req ? "true" : "false"}
        value={s[id]} onChange={(e) => set(id)(e.target.value)} />
    </div>);
  const boxes = Array.from({ length: 8 });
  return (
    <form id="application-form" className="application--form">
      <h2>Apply for this job</h2>
      {text("first_name", "First Name", true)}{text("last_name", "Last Name", true)}
      {text("email", "Email", true, "email")}
      <GHSelect id="country" label="Country" required options={COUNTRIES} value={s.country} onChange={set("country")} />
      {text("phone", "Phone", true, "tel")}
      <GHSelect id="candidate-location" label="Location (City)" required value={s.location} onChange={set("location")}
        loadOptions={(q) => CITIES.filter((c) => c.toLowerCase().startsWith(q.toLowerCase())).map((c, i) => ({ value: c, label: c }))} />
      <div className="file-upload">
        <div className="label upload-label" id="upload-label-resume">Resume/CV<span className="required">*</span></div>
        <div className="file-upload__wrapper"><button type="button">Attach</button><button type="button">Dropbox</button>
          <button type="button">Enter manually</button>
          <input id="resume" type="file" className="visually-hidden" accept=".pdf,.doc,.docx,.txt,.rtf"
            onChange={(e) => set("resume")(e.target.files[0].name)} style={{ position: "absolute", width: 1, height: 1, opacity: 0 }} /></div>
        {s.resume && <div className="file-upload__filename">{s.resume}</div>}
      </div>
      <div className="file-upload"><div className="label upload-label">Cover Letter</div>
        <input id="cover_letter" type="file" style={{ position: "absolute", width: 1, height: 1, opacity: 0 }} /></div>
      {text("linkedin", "LinkedIn Profile", false)}
      <GHSelect id="question_1001" label="Are you legally authorized to work in the United States?" required options={YN} value={s.auth} onChange={set("auth")} />
      <GHSelect id="question_1002" label="Will you now or in the future require sponsorship for employment visa status?" required options={YN} value={s.sponsor} onChange={set("sponsor")} />
      <GHSelect id="question_1003[]" label="How did you hear about this job?" isMulti options={["LinkedIn", "Company website", "Referral"].map((l) => ({ value: l, label: l }))} value={s.hear} onChange={set("hear")} />
      <div className="education--container"><h3 className="section-header">Education</h3>
        <GHSelect id="school--0" label="School" required value={s.school} onChange={set("school")}
          loadOptions={(q) => ["University of Texas at Arlington", "University of Texas at Austin", "University of Toronto"]
            .filter((c) => c.toLowerCase().includes(q.toLowerCase())).map((c) => ({ value: c, label: c }))} />
        <GHSelect id="degree--0" label="Degree" required value={s.degree} onChange={set("degree")}
          options={["High School", "Associate's Degree", "Bachelor's Degree", "Master's Degree", "Master of Business Administration (M.B.A.)", "Doctor of Philosophy (Ph.D.)"].map((l) => ({ value: l, label: l }))} />
        <GHSelect id="discipline--0" label="Discipline" required value={s.discipline} onChange={set("discipline")}
          options={["Biology", "Computer Engineering", "Computer Science", "Economics"].map((l) => ({ value: l, label: l }))} />
        <div className="field-wrapper"><label htmlFor="start-year--0" className="label">Start date year<span className="required">*</span></label>
          <input id="start-year--0" type="text" value={s.eduStart} onChange={(e) => set("eduStart")(e.target.value)} /></div>
        <GHSelect id="end-month--0" label="End date month" options={["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"].map((l) => ({ value: l, label: l }))} value={s.eduEndMonth} onChange={set("eduEndMonth")} />
        <div className="field-wrapper"><label htmlFor="end-year--0" className="label">End date year<span className="required">*</span></label>
          <input id="end-year--0" type="text" value={s.eduEnd} onChange={(e) => set("eduEnd")(e.target.value)} /></div>
      </div>
      <GHSelect id="question_1005" label="How did you find this job?" required options={["Company website", "Indeed", "Other"].map((l) => ({ value: l, label: l }))} value={s.found} onChange={set("found")} />
      <fieldset className="checkbox"><legend className="label">Which languages do you use professionally?</legend>
        {["Python", "Go", "Rust"].map((l) => <div className="checkbox__wrapper" key={l}>
          <input type="checkbox" id={`q_langs_${l}`} name="question_1004[]" checked={s.langs.includes(l)}
            onChange={(e) => set("langs")(e.target.checked ? [...s.langs, l] : s.langs.filter((x) => x !== l))} />
          <label htmlFor={`q_langs_${l}`}>{l}</label></div>)}
      </fieldset>
      <div className="eeoc__container"><h3>Voluntary Self-Identification</h3>
        <GHSelect id="gender" label="Gender" options={["Male", "Female", "Decline To Self Identify"].map((l) => ({ value: l, label: l }))} value={s.gender} onChange={set("gender")} />
      </div>
      {s.askCode && <div className="security-code"><div role="alert" className="error-message">{s.code.length === 8 ? "Incorrect security code" : "Please enter the security code we emailed you."}</div>
        <label className="label" htmlFor="security-input-0">Security code<span className="required">*</span></label>
        <p>Copy and paste the 8-character code we sent to your email.</p>
        <div className="security-code__inputs">{boxes.map((_, i) => <input key={i} id={`security-input-${i}`} maxLength={1} type="text"
          value={s.code[i] || ""} onChange={(e) => { const c = s.code.padEnd(8, " ").split(""); c[i] = e.target.value || " "; set("code")(c.join("").trimEnd()); }}
          style={{ width: 24 }} />)}</div></div>}
      <button type="submit" onClick={(e) => {                // like Greenhouse: the emailed code is asked AFTER Submit
        e.preventDefault();
        if (s.code !== "Hk7pQ2xa") { setS((p) => ({ ...p, askCode: true, codeAsked: (p.codeAsked || 0) + 1 })); return; }
        set("submitted")(true); }}>Submit application</button>
      {s.submitted && <div className="confirmation">Thank you for applying. Your application has been received.</div>}
      {dump({ ...s, school: s.school && s.school.label, degree: s.degree && s.degree.label, discipline: s.discipline && s.discipline.label,
        eduEndMonth: s.eduEndMonth && s.eduEndMonth.label, found: s.found && s.found.label, country: s.country && s.country.label, location: s.location && s.location.label, auth: s.auth && s.auth.label,
        sponsor: s.sponsor && s.sponsor.label, hear: s.hear.map((h) => h.label), gender: s.gender && s.gender.label })}
    </form>);
}

// ------------------------------------------------------------------ Ashby
function Ashby() {
  const [s, setS] = useState({ name: "", email: "", phone: "", location: "", resume: "", autofill: "", relocate: "",
    years: "", agree: false, pronouns: "", where: [], cover: "", team: "" });
  const set = (k) => (v) => setS((p) => ({ ...p, [k]: v }));
  const [locOpen, setLocOpen] = useState(false);
  const [locQ, setLocQ] = useState("");
  const [locOpts, setLocOpts] = useState([]);
  const [prOpen, setPrOpen] = useState(false);
  const entry = (id, label, req, child) => (
    <div className="ashby-application-form-field-entry" key={id}>
      <label className={"ashby-application-form-question-title" + (req ? " _required_101oc_92" : "")} htmlFor={id}>{label}</label>
      {child}
    </div>);
  return (
    <div className="ashby-application-form-container">
      <div className="ashby-application-form-autofill-input-root">
        <p>Autofill from resume</p><p>Upload your resume here to autofill key application fields.</p>
        <input type="file" style={{ position: "absolute", opacity: 0, width: 1, height: 1 }} onChange={(e) => set("autofill")(e.target.files[0].name)} />
        <button type="button">Upload file</button>
      </div>
      {entry("_systemfield_name", "Name", true, <input id="_systemfield_name" value={s.name} onChange={(e) => set("name")(e.target.value)} />)}
      {entry("_systemfield_email", "Email", true, <input id="_systemfield_email" type="email" value={s.email} onChange={(e) => set("email")(e.target.value)} />)}
      {entry("_systemfield_resume", "Resume", true, <div><input id="_systemfield_resume" type="file" style={{ position: "absolute", opacity: 0, width: 1, height: 1 }}
        onChange={(e) => set("resume")(e.target.files[0].name)} /><button type="button">Upload File</button>{s.resume && <span>{s.resume}</span>}</div>)}
      {entry("phone_q", "Phone Number", false, <input id="phone_q" type="tel" value={s.phone} onChange={(e) => set("phone")(e.target.value)} />)}
      {entry("_systemfield_location", "Location", true, <div>
        <input id="_systemfield_location" role="combobox" aria-expanded={locOpen} aria-controls="loc-list" placeholder="Start typing..."
          value={locQ} onChange={(e) => { setLocQ(e.target.value); setLocOpen(true); setTimeout(() => setLocOpts(CITIES.filter((c) => c.toLowerCase().startsWith(e.target.value.toLowerCase()))), 300); }} />
        {locOpen && locQ && <div role="listbox" id="loc-list">{locOpts.map((c) => <div role="option" key={c} aria-selected="false"
          onMouseDown={(e) => e.preventDefault()} onClick={() => { set("location")(c); setLocQ(c); setLocOpen(false); }}>{c}</div>)}</div>}
      </div>)}
      <div className="ashby-application-form-field-entry">
        <label className="ashby-application-form-question-title _required_101oc_92">Are you open to relocating to Austin?</label>
        <div className="_yesno_hkyf8_143">{["Yes", "No"].map((o) => <button type="button" key={o}
          className={"_option_hkyf8_35" + (s.relocate === o ? " _active_hkyf8_58" : "")}
          onClick={() => set("relocate")(s.relocate === o ? "" : o)}>{o}</button>)}</div>
      </div>
      <fieldset className="ashby-application-form-field-entry">
        <label className="ashby-application-form-question-title _required_101oc_92">How many years of Python experience do you have?</label>
        {["0-2", "3-5", "6+"].map((o) => <label key={o}><input type="radio" name="years_q" checked={s.years === o} onChange={() => set("years")(o)} />{o}</label>)}
      </fieldset>
      <fieldset className="ashby-application-form-field-entry">
        <label className="ashby-application-form-question-title _required_101oc_92">Where are you located?</label>
        {["New York, NY", "San Francisco, CA", "Remote - US", "Open to relocation"].map((o) => <label key={o} className="_option_x" style={{ display: "block" }}>
          <input type="checkbox" name="where_q" style={{ position: "absolute", opacity: 0, width: 1, height: 1 }} checked={s.where.includes(o)}
            onChange={(e) => set("where")(e.target.checked ? [...s.where, o] : s.where.filter((x) => x !== o))} />{o}</label>)}
      </fieldset>
      <div className="ashby-application-form-field-entry">
        <label className="ashby-application-form-question-title" id="team-q">Which team are you most excited about?</label>
        <div role="radiogroup" aria-labelledby="team-q">{["Platform", "Product", "Data"].map((o) => <label key={o}>
          <input type="radio" name="team_q" checked={s.team === o} onChange={() => set("team")(o)} />{o}</label>)}</div>
      </div>
      <div className="ashby-application-form-field-entry">
        <label className="ashby-application-form-question-title" id="cover-q">Cover letter</label>
        <div contentEditable="true" role="textbox" aria-labelledby="cover-q" suppressContentEditableWarning
          style={{ minHeight: 40, border: "1px solid #ccc" }} onInput={(e) => set("cover")(e.currentTarget.innerText)} />
      </div>
      {entry("pronouns_q", "Pronouns", false, <div>
        <input id="pronouns_q" role="combobox" aria-expanded={prOpen} aria-controls="pr-list" readOnly value={s.pronouns} placeholder="Select..."
          onClick={() => setPrOpen(!prOpen)} />
        {prOpen && <div role="listbox" id="pr-list">{["He/him", "She/her", "They/them", "Prefer not to say"].map((c) => <div role="option" key={c}
          onClick={() => { set("pronouns")(c); setPrOpen(false); }}>{c}</div>)}</div>}</div>)}
      <div className="ashby-application-form-field-entry">
        <label className="ashby-application-form-question-title _required_101oc_92">Privacy</label>
        <label><input type="checkbox" name="agree_q" checked={s.agree} onChange={(e) => set("agree")(e.target.checked)} />I agree to the privacy notice</label>
      </div>
      {s.submitted ? <div>Thank you for applying! We received your application.</div> :
        <button type="submit" className="ashby-application-form-submit-button" onClick={(e) => { e.preventDefault(); set("submitted")(true); }}>Submit Application</button>}
      {dump(s)}
    </div>);
}

// ------------------------------------------------------------------ Workday
function WDLabel({ id, text, req }) {
  return <label htmlFor={id}>{text}{req && <abbr title="required" className="css-1ra9q6r">*</abbr>}</label>;
}
function WDSelect({ id, label, req, options, value, onChange, wrapped }) {
  const [open, setOpen] = useState(false);
  const list = <ul role="listbox" data-automation-id="selectWidget-list" style={wrapped ? {} : { maxHeight: 120, overflow: "auto" }}>{options.map((o) =>
      <li role="option" key={o} data-automation-id="promptOption" aria-selected={o === value}
        onMouseDown={(e) => e.preventDefault()} onClick={() => { onChange(o); setOpen(false); }}><div>{o}</div></li>)}</ul>;
  return <div data-automation-id={`formField-${id}`}>
    <WDLabel id={id} text={label} req={req} />
    <button type="button" id={id} aria-haspopup="listbox" aria-label={`${label} ${value || "Select One"}${req ? " Required" : ""}`}
      onClick={() => setOpen(!open)}>{value || "Select One"}</button>
    {open && (wrapped ? <div data-automation-id="popup" style={{ maxHeight: 150, overflowY: "auto" }}>{list}</div> : list)}
  </div>;
}
const SOURCES = { "Job Board": ["Indeed", "Glassdoor"], "Social Media": ["Facebook", "LinkedIn Job Posting", "Twitter"], "Employee Referral": null };
function WDPrompt({ id, label, req, value, onChange }) {
  const [q, setQ] = useState("");
  const [list, setList] = useState(null);
  const pick = (o) => {
    if (SOURCES[o]) setList(SOURCES[o]);
    else { onChange(o); setList(null); setQ(""); }
  };
  const search = () => {
    if (!q) return setList(Object.keys(SOURCES));
    setList([]);                               // like some tenants: the search finds nothing ("No Items.")
  };
  return <div data-automation-id={`formField-${id}`}>
    <WDLabel id={id} text={label} req={req} />
    <div data-automation-id="multiselectInputContainer">
      {value && <div data-automation-id="selectedItem" title={value}>{value}</div>}
      <input id={id} data-uxi-widget-type="selectinput" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)}
        onClick={() => setList(Object.keys(SOURCES))} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); search(); } }} />
    </div>
    {list && <div role="listbox" data-automation-id="activeListContainer">{!list.length && <div>No Items.</div>}{list.map((o) =>
      <div role="option" key={o} data-automation-id="promptOption" onClick={() => pick(o)}>{o}</div>)}</div>}
  </div>;
}
// Workday's date: MM / DD / YYYY sections that only react to REAL key presses (and move on by themselves)
function WDDate({ id, label, req, value, onChange }) {
  const parts = (value || "//").split("/");
  const refs = [React.useRef(), React.useRef(), React.useRef()];
  const names = ["Month", "Day", "Year"], sizes = [2, 2, 4];
  const key = (i) => (e) => {
    if (!e.nativeEvent.isTrusted || !/^[0-9]$/.test(e.key)) return;
    e.preventDefault();
    const cur = (parts[i] || "").length >= sizes[i] ? "" : parts[i] || "";
    const next = [...parts];
    next[i] = cur + e.key;
    onChange(next.join("/"));
    if (next[i].length >= sizes[i] && i < 2) refs[i + 1].current.focus();
  };
  return <div data-automation-id={`formField-${id}`}><WDLabel id={`${id}-m`} text={label} req={req} />
    <div data-automation-id="dateInputWrapper">{names.map((n, i) =>
      <input key={n} ref={refs[i]} id={i === 0 ? `${id}-m` : undefined} data-automation-id={`dateSection${n}-input`} role="spinbutton"
        aria-label={n} value={parts[i] || ""} onChange={() => {}} onKeyDown={key(i)} style={{ width: 40 }} />)}
    </div></div>;
}
// Workday MM / YYYY date: two sections, real key presses only
function WDMonthYear({ id, label, req, value, onChange }) {
  const parts = (value || "/").split("/");
  const refs = [React.useRef(), React.useRef()];
  const key = (i) => (e) => {
    if (!e.nativeEvent.isTrusted || !/^[0-9]$/.test(e.key)) return;
    e.preventDefault();
    const size = i ? 4 : 2;
    const cur = (parts[i] || "").length >= size ? "" : parts[i] || "";
    const next = [...parts];
    next[i] = cur + e.key;
    onChange(next.join("/"));
    if (next[i].length >= size && i === 0) refs[1].current.focus();
  };
  return <div data-automation-id={`formField-${id}`}><WDLabel id={`${id}-m`} text={label} req={req} />
    <div data-automation-id="dateInputWrapper">{["Month", "Year"].map((n, i) =>
      <input key={n} ref={refs[i]} id={i === 0 ? `${id}-m` : undefined} data-automation-id={`dateSection${n}-input`} role="spinbutton"
        aria-label={n} value={parts[i] || ""} onChange={() => {}} onKeyDown={key(i)} style={{ width: 40 }} />)}</div></div>;
}
function WDExperience({ exps, setExps }) {
  const upd = (i, k) => (v) => setExps(exps.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  const blank = { title: "", company: "", location: "", current: false, from: "", to: "", desc: "" };
  return <div data-automation-id="workExperienceSection">
    <h3>Work Experience</h3>
    {exps.map((x, i) => <div key={i} role="group" aria-labelledby={`we-${i}`}>
      <h4 id={`we-${i}`}>Work Experience {i + 1}</h4>
      <button type="button" data-automation-id="panel-set-delete-button" onClick={(e) => {
        if (x.stubborn && !e.nativeEvent.isTrusted) return;   // like some tenants: only a real mouse click deletes it
        setExps(exps.filter((_, j) => j !== i));
      }}>Delete</button>
      <div data-automation-id="formField-jobTitle"><WDLabel id={`jt-${i}`} text="Job Title" req />
        <input id={`jt-${i}`} value={x.title} onChange={(e) => upd(i, "title")(e.target.value)} /></div>
      <div data-automation-id="formField-companyName"><WDLabel id={`co-${i}`} text="Company" req />
        <input id={`co-${i}`} value={x.company} onChange={(e) => upd(i, "company")(e.target.value)} /></div>
      <div data-automation-id="formField-location"><WDLabel id={`lo-${i}`} text="Location" />
        <input id={`lo-${i}`} value={x.location} onChange={(e) => upd(i, "location")(e.target.value)} /></div>
      <div data-automation-id="formField-currentlyWorkHere"><label htmlFor={`cw-${i}`}>I currently work here</label>
        <input type="checkbox" id={`cw-${i}`} checked={x.current} onChange={(e) => upd(i, "current")(e.target.checked)} /></div>
      <WDMonthYear id={`from-${i}`} label="From" req value={x.from} onChange={upd(i, "from")} />
      {!x.current && <WDMonthYear id={`to-${i}`} label="To" req value={x.to} onChange={upd(i, "to")} />}
      <div data-automation-id="formField-roleDescription"><WDLabel id={`rd-${i}`} text="Role Description" />
        <textarea id={`rd-${i}`} value={x.desc} onChange={(e) => upd(i, "desc")(e.target.value)} /></div>
    </div>)}
    <button type="button" data-automation-id="Add" onClick={() => setExps([...exps, { ...blank }])}>{exps.length ? "Add Another" : "Add"}</button>
  </div>;
}
const COUNTRIES_WD = ["Afghanistan", "Albania", "Algeria", "Argentina", "Australia", "Austria", "Belgium", "Brazil", "Canada",
  "Chile", "China", "Colombia", "Denmark", "Egypt", "Finland", "France", "Germany", "Greece", "India", "Ireland", "Italy",
  "Japan", "Mexico", "Netherlands", "Norway", "Poland", "Portugal", "Spain", "Sweden", "Switzerland", "Turkey", "Ukraine",
  "United Kingdom", "United States Minor Outlying Islands", "United States of America", "Uruguay", "Vietnam"];

function Workday() {
  const [page, setPage] = useState(1);
  const [s, setS] = useState({ source: "", prev: "", country: "", first: "", last: "", city: "", state: "", device: "",
    phonecode: "", phone: "", noncompete: "", auth: "", sponsor: "", certify: false, resume: "", address1: "", postal: "",
    sname: "", sdate: "", eduAdded: 0 });
  const [exps, setExps] = useState([
    { title: "Software Engineer", company: "Hint Health", location: "San Francisco CA", current: false, from: "01/2024", to: "08/2026", desc: "Developed healthcare platform services." },
    { title: "Engineer", company: "Old Corp", location: "Austin", current: false, from: "01/2019", to: "12/2023", desc: "Parsed from resume.",
      stubborn: true }]);
  const [err, setErr] = useState("");
  const [errs, setErrs] = useState({});
  const set = (k) => (v) => setS((p) => ({ ...p, [k]: v }));
  const txt = (id, label, req) => <div data-automation-id={`formField-${id}`}><WDLabel id={id} text={label} req={req} />
    <input id={id} type="text" aria-required={req ? "true" : undefined} aria-invalid={errs[id] ? "true" : undefined}
      value={s[id]} onChange={(e) => set(id)(e.target.value)} />
    {errs[id] && <div data-automation-id="errorMessage" style={{ color: "red" }}>{errs[id]}</div>}</div>;
  const next = () => {
    const need = page === 1 ? ["source", "prev", "country", "first", "last", "address1", "postal", "device", "phone"]
      : page === 3 ? ["auth", "sponsor"] : page === 4 ? ["sname", "sdate"] : [];
    const miss = need.filter((k) => !s[k]);
    const e = {};
    if (page === 1) {                       // like Workday: per-field red text + the "Errors Found" box
      if (s.phone && !/^[0-9]+$/.test(s.phone)) e.phone = "Error: Enter a valid phone number (numbers only).";
      if (!s.noncompete) e.noncompete = "Error: The field Are you bound by a non-compete agreement? is required and must have a value.";
    }
    setErrs(e);
    if (miss.length || Object.keys(e).length) return setErr(`Errors Found ${miss.length + Object.keys(e).length}`);
    setErr(""); setPage(page + 1);
  };
  return <div data-automation-id="applyFlowPage">
    <div data-automation-id="progressBar"><h2 data-automation-id="progressBarActiveStep">{["", "My Information", "My Experience", "Application Questions", "Self Identify", "Review"][page]}</h2></div>
    {err && <div role="alert" data-automation-id="errorMessage">{err}</div>}
    {page === 1 && <div>
      <WDPrompt id="source--source" label="How Did You Hear About Us?" req value={s.source} onChange={set("source")} />
      <fieldset data-automation-id="formField-candidateIsPreviousWorker"><legend><label>Have you previously worked for Acme?<abbr title="required">*</abbr></label></legend>
        {["Yes", "No"].map((o) => <div key={o}><input type="radio" id={`prev-${o}`} name="candidateIsPreviousWorker" checked={s.prev === o} onChange={() => set("prev")(o)} />
          <label htmlFor={`prev-${o}`}>{o}</label></div>)}</fieldset>
      <WDSelect id="country--country" label="Country" req wrapped options={COUNTRIES_WD} value={s.country} onChange={set("country")} />
      {txt("first", "First Name", true)}{txt("last", "Last Name", true)}{txt("address1", "Address Line 1", true)}
      {txt("city", "City", false)}{txt("postal", "Postal Code", true)}
      <WDSelect id="address--countryRegion" label="State" options={["Arizona", "California", "Texas", "Washington"]} value={s.state} onChange={set("state")} />
      <WDSelect id="phoneNumber--phoneType" label="Phone Device Type" req options={["Home", "Landline", "Mobile Phone", "Work"]} value={s.device} onChange={set("device")} />
      <WDSelect id="phoneNumber--countryPhoneCode" label="Country Phone Code" options={["Canada (+1)", "United Kingdom (+44)", "United States of America (+1)"]} value={s.phonecode} onChange={set("phonecode")} />
      {txt("phone", "Phone Number", true)}
      <fieldset data-automation-id="formField-noncompete" aria-invalid={errs.noncompete ? "true" : undefined}>
        <legend>Are you bound by a non-compete agreement?</legend>
        {["No", "Yes"].map((o) => <div key={o}><input type="radio" id={`nc-${o}`} name="noncompete" checked={s.noncompete === o}
          onChange={() => set("noncompete")(o)} /><label htmlFor={`nc-${o}`}>{o}</label></div>)}
        {errs.noncompete && <div data-automation-id="errorMessage" style={{ color: "red" }}>{errs.noncompete}</div>}
      </fieldset>
    </div>}
    {page === 2 && <div><WDExperience exps={exps} setExps={setExps} />
      <div data-automation-id="educationSection"><h3>Education</h3>
        <button type="button" data-automation-id="Add" onClick={() => set("eduAdded")(s.eduAdded + 1)}>Add</button></div></div>}
    {page === 3 && <div>
      <div data-automation-id="formField-resume"><h3>Resume/CV</h3><p>Upload a file (5MB max)</p>
        <input type="file" data-automation-id="file-upload-input-ref" style={{ position: "absolute", opacity: 0, width: 1, height: 1 }}
          onChange={(e) => set("resume")(e.target.files[0].name)} />
        <button type="button" data-automation-id="select-files">Select files</button>
        {s.resume && <div data-automation-id="file-upload-item">{s.resume}</div>}</div>
      <WDSelect id="q1" label="Are you legally authorized to work in the country in which this job is located?" req options={["Yes", "No"]} value={s.auth} onChange={set("auth")} />
      <WDSelect id="q2" label="Will you now or in the future require sponsorship?" req options={["Yes", "No"]} value={s.sponsor} onChange={set("sponsor")} />
      <div data-automation-id="formField-certify"><input type="checkbox" id="certify" checked={s.certify} onChange={(e) => set("certify")(e.target.checked)} />
        <label htmlFor="certify">I certify that the information provided is true</label></div>
    </div>}
    {page === 4 && <div>
      <h3>Voluntary Self-Identification of Disability</h3>
      <div data-automation-id="formField-name">{txt("sname", "Name", true)}</div>
      <WDDate id="sdate" label="Date" req value={s.sdate} onChange={set("sdate")} />
    </div>}
    {page === 5 && <div><p>{s.submitted ? "Congratulations! Your application has been submitted." : "Review your application."}</p></div>}
    <div data-automation-id="pageFooter">
      {page > 1 && <button type="button" data-automation-id="pageFooterBackButton" onClick={() => setPage(page - 1)}>Back</button>}
      {page < 5 ? <button type="button" data-automation-id="pageFooterNextButton" onClick={next}>Save and Continue</button>
                : <button type="button" data-automation-id="pageFooterNextButton" onClick={() => set("submitted")(true)}>Submit</button>}
    </div>
    {dump({ ...s, page, exps })}
  </div>;
}

const which = location.hash.slice(1) || "greenhouse";
createRoot(document.getElementById("root")).render(which === "ashby" ? <Ashby /> : which === "workday" ? <Workday /> : <Greenhouse />);
