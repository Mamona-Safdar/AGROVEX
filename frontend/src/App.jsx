import React, { useEffect, useMemo, useState } from "react";

const API_BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";
const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const SOIL_OPTIONS = [
  "Use Okara estimate", "Clay", "Silty clay", "Clay loam", "Silt loam",
  "Loam", "Sandy loam", "Sandy clay loam", "Sand", "Other / unsure",
];
const IRRIGATION_OPTIONS = ["Canal / reliable", "Tube well", "Rain-fed / limited", "Not sure"];

function scoreLabel(score) {
  if (score == null) return "Not scored";
  if (score >= 80) return "Strong screening fit";
  if (score >= 60) return "Promising screening fit";
  if (score >= 40) return "Needs review";
  return "Low screening fit";
}

function ScoreBar({ score }) {
  return (
    <div className="score-track" aria-label={score == null ? "Not scored" : `${score} percent screening index`}>
      <span style={{ width: `${score ?? 0}%` }} />
    </div>
  );
}

function App() {
  const [form, setForm] = useState({
    planting_month: "November",
    soil_texture: "Use Okara estimate",
    irrigation: "Not sure",
    soil_tested: false,
    previous_crop: "",
  });
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [apiReady, setApiReady] = useState(false);

  useEffect(() => {
    fetch(`${API_BASE}/api/health`)
      .then((response) => response.ok ? response.json() : Promise.reject())
      .then(() => setApiReady(true))
      .catch(() => setApiReady(false));
  }, []);

  const ranked = result?.recommendations ?? [];
  const topPick = ranked[0];
  const update = (key, value) => setForm((current) => ({ ...current, [key]: value }));

  async function handleSubmit(event) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const response = await fetch(`${API_BASE}/api/recommend`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(form),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || "Unable to generate screening results.");
      setResult(payload);
    } catch (requestError) {
      setError(requestError.message || "Could not reach the recommendation service.");
    } finally {
      setLoading(false);
    }
  }

  const seasonLabel = useMemo(() => {
    const month = form.planting_month;
    if (["October", "November", "December", "January"].includes(month)) return "Rabi window";
    if (["May", "June", "July", "August"].includes(month)) return "Kharif window";
    return "Transition window";
  }, [form.planting_month]);

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="#top" aria-label="AGROVEX home">
          <span className="brand-mark">A</span>
          <span>AGROVEX<span className="brand-dot">.</span></span>
        </a>
        <div className="topbar-right">
          <span className={`service-status ${apiReady ? "online" : "offline"}`}>
            <i /> {apiReady ? "Recommendation service online" : "Connect recommendation service"}
          </span>
          <span className="location-pill"><span>⌖</span> Okara, Punjab</span>
        </div>
      </header>

      <main id="top" className="page-wrap">
        <section className="hero">
          <div className="hero-copy">
            <div className="eyebrow"><span className="eyebrow-line" /> FIELD-READY DECISION SUPPORT</div>
            <h1>Plan your next<br /><em>growing season.</em></h1>
            <p className="hero-text">Share a few details about your field. AGROVEX screens crop options against Okara climate, a regional crop calendar, published crop norms, and soil information.</p>
            <div className="hero-meta">
              <span><b>10 years</b> climate history</span>
              <span className="meta-divider" />
              <span><b>23 crops</b> in reference norms</span>
              <span className="meta-divider" />
              <span><b>Okara</b> focused</span>
            </div>
          </div>
          <div className="hero-art" aria-hidden="true">
            <div className="sun" />
            <div className="field field-back" />
            <div className="field field-mid" />
            <div className="field field-front" />
            <div className="plant plant-one"><i /><b /><span /></div>
            <div className="plant plant-two"><i /><b /><span /></div>
            <div className="plant plant-three"><i /><b /><span /></div>
            <div className="art-caption"><span className="caption-icon">✦</span> Grown for your ground</div>
          </div>
        </section>

        <section className="content-grid">
          <aside className="input-card">
            <div className="card-heading">
              <div><span className="step-tag">YOUR FIELD</span><h2>Tell us about it</h2></div>
              <span className="card-leaf">✳</span>
            </div>
            <p className="muted intro-copy">These details tailor the shortlist to your intended planting window and field conditions.</p>

            <form onSubmit={handleSubmit}>
              <label className="field-label" htmlFor="planting-month">When do you plan to sow?</label>
              <div className="select-wrap">
                <span className="field-icon">▦</span>
                <select id="planting-month" value={form.planting_month} onChange={(e) => update("planting_month", e.target.value)}>
                  {MONTHS.map((month) => <option key={month}>{month}</option>)}
                </select>
                <span className="season-chip">{seasonLabel}</span>
              </div>

              <label className="field-label" htmlFor="soil-texture">What is your soil texture?</label>
              <div className="select-wrap">
                <span className="field-icon">◒</span>
                <select id="soil-texture" value={form.soil_texture} onChange={(e) => update("soil_texture", e.target.value)}>
                  {SOIL_OPTIONS.map((soil) => <option key={soil}>{soil}</option>)}
                </select>
              </div>
              <p className="field-hint">Choose “Use Okara estimate” if you don’t know. A soil test is more reliable than a mapped estimate.</p>

              <label className="field-label" htmlFor="irrigation">How reliable is irrigation?</label>
              <div className="select-wrap">
                <span className="field-icon">⌁</span>
                <select id="irrigation" value={form.irrigation} onChange={(e) => update("irrigation", e.target.value)}>
                  {IRRIGATION_OPTIONS.map((choice) => <option key={choice}>{choice}</option>)}
                </select>
              </div>
              <p className="field-hint">Water availability is shown as a caution; the data does not support a reliable water-balance score yet.</p>

              <label className="field-label" htmlFor="previous-crop">What did you grow here last? <span className="optional">Optional</span></label>
              <input id="previous-crop" className="text-input" type="text" placeholder="e.g. cotton, wheat, fallow" maxLength={80} value={form.previous_crop} onChange={(e) => update("previous_crop", e.target.value)} />
              <p className="field-hint">Rotation and disease effects are not modeled; this is included as a reminder for review.</p>

              <label className="check-row">
                <input type="checkbox" checked={form.soil_tested} onChange={(e) => update("soil_tested", e.target.checked)} />
                <span className="custom-check" />
                <span>I have recent soil-test results</span>
              </label>

              {error && <div className="error-box" role="alert">{error}</div>}
              <button className="submit-button" type="submit" disabled={loading}>
                {loading ? "Screening crops…" : "Find suitable crops"}
                <span>↗</span>
              </button>
              <div className="privacy-note"><span>◇</span> Your field inputs are used for this screening only.</div>
            </form>
          </aside>

          <section className="results-column" aria-live="polite">
            {!result ? (
              <div className="empty-state">
                <div className="empty-illustration"><span className="empty-sun">☼</span><span className="empty-leaf leaf-a">◜</span><span className="empty-leaf leaf-b">◝</span><span className="empty-ground" /></div>
                <span className="step-tag">YOUR FIELD REPORT</span>
                <h2>Your shortlist<br />starts here.</h2>
                <p>Submit your field details to see crops whose calendar and reference needs appear most compatible with the selected Okara growing window.</p>
                <div className="empty-checklist"><span><b>01</b> Calendar fit</span><span><b>02</b> Climate screen</span><span><b>03</b> Soil compatibility</span></div>
              </div>
            ) : (
              <>
                <div className="result-heading">
                  <div><span className="step-tag">YOUR FIELD REPORT · {result.planting_month.toUpperCase()}</span><h2>Options for your season</h2></div>
                  <span className="result-count">{ranked.length} {ranked.length === 1 ? "option" : "options"}</span>
                </div>
                {topPick ? (
                  <article className="top-pick">
                    <div className="pick-topline"><span className="pick-badge">TOP SCREENING MATCH</span><span className="pick-location">⌖ {result.location}</span></div>
                    <div className="pick-main"><div><h3>{topPick.crop}</h3><p>{topPick.calendar_entry} · sowing appears in {result.planting_month}</p></div><div className="score-orb"><strong>{topPick.score ?? "—"}</strong><small>screen index</small></div></div>
                    <div className="pick-score-label">{scoreLabel(topPick.score)}</div>
                    <ScoreBar score={topPick.score} />
                    <div className="fit-grid">
                      <div><span>Climate fit</span><b>{topPick.climate_fit == null ? "Not scored" : `${topPick.climate_fit}%`}</b></div>
                      <div><span>Soil fit</span><b>{topPick.soil_fit == null ? "Not scored" : `${topPick.soil_fit}%`}</b></div>
                      <div><span>Soil input</span><b>{result.soil_texture_used}</b></div>
                    </div>
                    <div className="reason-box"><span>WHY IT APPEARS</span><ul>{topPick.reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul></div>
                  </article>
                ) : (
                  <div className="no-options"><span>☼</span><h3>No mapped crop is listed for sowing in {result.planting_month}.</h3><p>Try a different planting month, or consult a local agronomist about crops not represented in the source files.</p></div>
                )}

                {ranked.length > 1 && <div className="alternatives"><div className="alternatives-title"><div><span className="step-tag">ALSO CONSIDER</span><h3>Other calendar matches</h3></div><span className="small-muted">Ranked by screening index</span></div>
                  {ranked.slice(1).map((item, index) => (
                    <article className="alternative-row" key={`${item.crop}-${item.calendar_entry}`}>
                      <span className="rank-number">0{index + 2}</span>
                      <div className="alternative-info"><strong>{item.crop}</strong><span>{item.calendar_entry} · {scoreLabel(item.score)}</span><ScoreBar score={item.score} /></div>
                      <strong className="alternative-score">{item.score == null ? "—" : `${item.score}%`}</strong>
                    </article>
                  ))}
                </div>}
                <div className="caution-card"><span className="caution-icon">!</span><div><strong>Use this as a shortlist, not a guarantee.</strong><p>{result.warnings[0]} Confirm soil, irrigation, variety, and market conditions with local agricultural experts.</p></div></div>
              </>
            )}
          </section>
        </section>

        <section className="method-strip">
          <div className="method-icon">i</div>
          <div><strong>How this screening works</strong><p>The API checks the regional sowing calendar, compares Okara 2016–2025 monthly climate normals with reference temperature bands, and screens soil-texture wording. It is not trained on crop yields, does not calculate profit, and does not score water adequacy.</p></div>
          <a href="#method" onClick={(event) => event.preventDefault()}>Transparent by design <span>↗</span></a>
        </section>
      </main>
      <footer className="footer"><span>AGROVEX <i>·</i> Okara crop decision support</span><span>Prototype · Not a substitute for local agronomic advice</span></footer>
    </div>
  );
}

export default App;
