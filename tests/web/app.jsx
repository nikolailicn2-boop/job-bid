import React, { useState, useRef } from "react";
import { createRoot } from "react-dom/client";

const COUNTRIES = ["Afghanistan","Albania","Algeria","Argentina","Australia","Austria","Belgium","Brazil","Canada","Chile",
  "China","Denmark","Egypt","Finland","France","Germany","India","Ireland","Italy","Japan","Mexico","Netherlands",
  "Norway","Poland","Spain","Sweden","Ukraine","United Kingdom","United States","Uruguay"];

// a react-select style searchable dropdown: opens on mousedown / ArrowDown, filters on typing, picks on click
function Combo({ id, label, value, onChange, options, required }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const shown = options.filter((o) => o.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="field">
      <label id={id + "-label"} htmlFor={id}>{label}{required ? " *" : ""}</label>
      <div className="select__container">
        <div className="select__value">{value || "Select..."}</div>
        <input id={id} role="combobox" aria-labelledby={id + "-label"} aria-controls={id + "-list"} aria-expanded={open}
          aria-required={required ? "true" : "false"} value={q} autoComplete="off"
          onMouseDown={() => setOpen(true)} onKeyDown={(e) => { if (e.key === "ArrowDown") setOpen(true); if (e.key === "Escape") setOpen(false); }}
          onChange={(e) => { setQ(e.target.value); setOpen(true); }} onBlur={() => setTimeout(() => setOpen(false), 150)} />
        {open && <div id={id + "-list"} role="listbox" style={{ maxHeight: 120, overflowY: "auto" }}>
          {shown.map((o) => <div key={o} role="option" style={{ height: 24 }}
            onClick={() => { onChange(o); setQ(""); setOpen(false); }}>{o}</div>)}
          {!shown.length && <div role="option">No options</div>}
        </div>}
      </div>
    </div>);
}

function App() {
  const [s, set] = useState({ first: "", last: "", email: "", phone: "", country: "", hear: "", auth: "",
                              langs: [], ack: false, why: "", resume: "", cover: "", onsite: "", exp: "" });
  const up = (k) => (e) => set((p) => ({ ...p, [k]: e.target.value }));
  return (
    <form>
      <h1>Apply for this job</h1>
      <div className="field"><label htmlFor="first">First Name<span> *</span></label><input id="first" required value={s.first} onChange={up("first")} /></div>
      <div className="field"><label htmlFor="last">Last Name *</label><input id="last" required value={s.last} onChange={up("last")} /></div>
      <div className="field"><label htmlFor="email">Email *</label><input id="email" type="email" required value={s.email} onChange={up("email")} /></div>
      <div className="field"><label htmlFor="phone">Phone</label><input id="phone" type="tel" value={s.phone} onChange={up("phone")} /></div>
      <Combo id="country" label="Country" required value={s.country} options={COUNTRIES} onChange={(v) => set((p) => ({ ...p, country: v }))} />
      <div className="field"><label htmlFor="hear">How did you hear about us?</label>
        <select id="hear" value={s.hear} onChange={up("hear")}><option value="">Select...</option>
          <option value="li">LinkedIn</option><option value="ref">Referral</option><option value="web">Company website</option></select></div>
      <div className="field"><div className="q">Are you legally authorized to work in the United States? *</div>
        {["Yes", "No"].map((o) => <label key={o}><input type="radio" name="auth" value={o} checked={s.auth === o} onChange={up("auth")} />{o}</label>)}</div>
      <fieldset><legend>Which languages do you use professionally?</legend>
        {["Python", "Go", "Rust"].map((o) => <label key={o}><input type="checkbox" name="langs" checked={s.langs.includes(o)}
          onChange={(e) => set((p) => ({ ...p, langs: e.target.checked ? [...p.langs, o] : p.langs.filter((x) => x !== o) }))} />{o}</label>)}</fieldset>
      <div className="field"><label><input type="checkbox" required checked={s.ack} onChange={(e) => set((p) => ({ ...p, ack: e.target.checked }))} />I acknowledge the privacy policy *</label></div>
      <div className="field"><div className="q">Are you willing to work onsite in Austin? *</div>
        <div className="yesno">{["Yes", "No"].map((o) => <button type="button" key={o} className={s.onsite === o ? "_option_x _active_y" : "_option_x"}
          onClick={() => set((p) => ({ ...p, onsite: o }))}>{o}</button>)}</div></div>
      <div className="field"><div id="exp-q">Years of professional experience *</div>
        <div role="radiogroup" aria-labelledby="exp-q">{["0-2", "3-5", "6+"].map((o) => <div role="radio" tabIndex={0} key={o}
          aria-checked={s.exp === o} onClick={() => set((p) => ({ ...p, exp: o }))}>{o}</div>)}</div></div>
      <div className="field"><label htmlFor="why">Why do you want to work at Livefront?</label><textarea id="why" value={s.why} onChange={up("why")} /></div>
      <div className="field"><label htmlFor="resume">Resume/CV *</label><input id="resume" type="file" accept=".pdf,.doc,.docx"
        onChange={(e) => set((p) => ({ ...p, resume: e.target.files[0] ? e.target.files[0].name : "" }))} />{s.resume && <span>{s.resume}</span>}</div>
      <div className="field"><label htmlFor="cover">Cover Letter</label><input id="cover" type="file"
        onChange={(e) => set((p) => ({ ...p, cover: e.target.files[0] ? e.target.files[0].name : "" }))} /></div>
      <div className="actions"><button type="button">Save draft</button><button type="submit" onClick={(e) => e.preventDefault()}>Submit application</button></div>
      <pre id="state">{JSON.stringify(s)}</pre>
    </form>);
}
createRoot(document.getElementById("root")).render(<App />);
