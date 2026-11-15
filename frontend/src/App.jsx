import React, { useEffect, useState } from "react";

const API_BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const SOIL_OPTIONS = ["Use Okara estimate", "Clay", "Silty clay", "Clay loam", "Silt loam", "Loam", "Sandy loam", "Sandy clay loam", "Sand", "Other / unsure"];
const IRRIGATION_OPTIONS = ["Canal / reliable", "Tube well", "Rain-fed / limited", "Not sure"];

function ScoreBar({ score, label = "screening index" }) {
  const value = score == null ? 0 : Math.max(0, Math.min(100, score));
  return <div className="score-bar" role="img" aria-label={score == null ? `${label} unavailable` : `${label} ${score} percent`}><span style={{ width: `${value}%` }} /></div>;
}

function CropComparisonChart({ crops }) {
  const metrics = [
    { key: "score", label: "Overall index", className: "overall" },
    { key: "climate_fit", label: "Climate", className: "climate" },
    { key: "soil_fit", label: "Soil", className: "soil" },
  ];
  return <div className="comparison-chart" role="group" aria-label="Crop screening comparison chart">
    <div className="chart-legend">{metrics.map((metric) => <span key={metric.key}><i className={metric.className} />{metric.label}</span>)}</div>
    <div className="chart-axis"><span>Crop</span>{metrics.map((metric) => <span key={metric.key}>{metric.label}</span>)}</div>
    {crops.map((crop, index) => <div className={`comparison-row ${index === 0 ? "is-top" : ""}`} key={`${crop.crop}-${crop.calendar_entry}`}>
      <div className="comparison-crop"><i>{String(index + 1).padStart(2, "0")}</i><strong>{crop.crop}</strong></div>
      {metrics.map((metric) => {
        const value = crop[metric.key];
        return <div className={`comparison-metric metric-${metric.className}`} key={metric.key}>
          {value == null ? <span className="not-scored">—</span> : <><ScoreBar score={value} label={metric.label} /><strong>{Math.round(value)}%</strong></>}
        </div>;
      })}
    </div>)}
    <p className="chart-footnote">Indices compare source requirements and regional climate/soil references. A dash means the factor was not scored.</p>
  </div>;
}

function App() {
  const [form, setForm] = useState({ planting_month: "November", soil_texture: "Use Okara estimate", irrigation: "Not sure", soil_tested: false, previous_crop: "" });
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [apiReady, setApiReady] = useState(false);

  useEffect(() => {
    fetch(`${API_BASE}/api/health`).then((response) => {
      if (!response.ok) throw new Error("API unavailable");
      return response.json();
    }).then(() => setApiReady(true)).catch(() => setApiReady(false));
  }, []);

  const update = (key, value) => setForm((current) => ({ ...current, [key]: value }));
  const ranked = result?.recommendations ?? [];
  const topPick = ranked[0];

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
      if (!response.ok) {
        const detail = typeof payload.detail === "string" ? payload.detail : "Unable to prepare recommendations.";
        if (/import openpyxl|openpyxl/i.test(detail)) {
          throw new Error("This API instance is still using the old Excel-based data loader. Restart it from the latest project files to use the supplied CSV datasets.");
        }
        throw new Error(detail);
      }
      setResult(payload);
      setApiReady(true);
    } catch (requestError) {
      setError(requestError.message || "Could not reach the recommendation service.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="#top" aria-label="AGROVEX home"><span className="brand-mark">A</span><span>AGROVEX</span></a>
        <div className="header-meta"><span className={`service-status ${apiReady ? "online" : ""}`}><i />{apiReady ? "Service connected" : "Service offline"}</span><span className="location-pill">Okara, Punjab</span></div>
      </header>

      <main id="top" className="main-wrap">
        <section className="intro">
          <div className="eyebrow">FIELD PLANNING · OKARA</div>
          <h1>Make your next<br /><span>season count.</span></h1>
          <p>Choose a planting month and share a little about your field. Get a practical crop shortlist and reference rotation options.</p>
        </section>

        <form className="field-form" onSubmit={handleSubmit}>
          <div className="form-title"><div><span className="eyebrow">YOUR FIELD</span><h2>Start with a few details</h2></div><span className="required-note">Required fields marked *</span></div>
          <div className="form-grid">
            <label className="input-group"><span>Planned sowing month <b>*</b></span><select value={form.planting_month} onChange={(event) => update("planting_month", event.target.value)} required>{MONTHS.map((month) => <option key={month}>{month}</option>)}</select></label>
            <label className="input-group"><span>Soil texture</span><select value={form.soil_texture} onChange={(event) => update("soil_texture", event.target.value)}>{SOIL_OPTIONS.map((soil) => <option key={soil}>{soil}</option>)}</select><small>Use the Okara estimate if you are unsure.</small></label>
            <label className="input-group"><span>Previous crop <small className="inline-optional">Optional</small></span><input type="text" placeholder="e.g. rice, cotton, wheat" maxLength={80} value={form.previous_crop} onChange={(event) => update("previous_crop", event.target.value)} /></label>
          </div>
          <details className="more-inputs"><summary>More field details <span>Optional</span></summary><div className="form-grid extra-grid"><label className="input-group"><span>Irrigation access</span><select value={form.irrigation} onChange={(event) => update("irrigation", event.target.value)}>{IRRIGATION_OPTIONS.map((choice) => <option key={choice}>{choice}</option>)}</select></label><label className="soil-check"><input type="checkbox" checked={form.soil_tested} onChange={(event) => update("soil_tested", event.target.checked)} /><span>I have a recent soil test</span></label><p className="advanced-note">Irrigation and soil-test status add context; they are not currently used to calculate the crop screening score.</p></div></details>
          {error && <div className="error-message" role="alert"><strong>Could not prepare your report</strong><span>{error}</span></div>}
          <div className="form-actions"><p>Your details are used to prepare this report.</p><button className="primary-button" type="submit" disabled={loading}>{loading ? "Preparing report…" : "Get crop recommendations"}<span aria-hidden="true">→</span></button></div>
        </form>

        <section className="report" aria-live="polite">
          {!result ? <div className="report-empty"><span className="report-icon">01</span><div><h2>Your field report will appear here</h2><p>Submit the field details to see crop matches, screening evidence, and rotation references for your selected month.</p></div></div> : <>
            <div className="report-heading"><div><span className="eyebrow">FIELD REPORT · {result.planting_month.toUpperCase()}</span><h2>Recommendations</h2><p>{result.location} <span>·</span> {result.soil_texture_used} soil</p></div><span className="report-count">{ranked.length} crop {ranked.length === 1 ? "match" : "matches"}</span></div>

            {topPick ? <article className="recommendation-card">
              <div className="recommendation-label"><span>BEST SCREENING MATCH</span><span className="index-note">Relative screening index · not a probability</span></div>
              <div className="recommendation-main"><div><h3>{topPick.crop}</h3><p>Sowing window includes {result.planting_month}</p></div><div className="score-number"><strong>{topPick.score ?? "—"}</strong><span>INDEX</span></div></div>
              <ScoreBar score={topPick.score} />
              <div className="metric-grid"><div><span>Climate fit</span><strong>{topPick.climate_fit == null ? "Not scored" : `${topPick.climate_fit}%`}</strong></div><div><span>Soil fit</span><strong>{topPick.soil_fit == null ? "Not scored" : `${topPick.soil_fit}%`}</strong></div><div><span>Season</span><strong>{result.planting_month}</strong></div></div>
              <details className="evidence"><summary>Why this crop appears</summary><ul>{topPick.reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul></details>
            </article> : <div className="no-match"><strong>No crop match for this sowing month</strong><p>The source crop calendar does not list a mapped candidate for {result.planting_month}. Try another month or ask a local agronomist about crops outside the current dataset.</p></div>}

            {ranked.length > 0 && <section className="report-section chart-section"><div className="section-heading"><div><span className="eyebrow">CROP COMPARISON</span><h3>See how each option fits</h3></div><span>Top {Math.min(ranked.length, 6)} calendar matches</span></div><CropComparisonChart crops={ranked.slice(0, 6)} /></section>}

            <section className="report-section rotations-section"><div className="section-heading"><div><span className="eyebrow">ROTATION PLANNING</span><h3>Model rotation options</h3></div><span>{result.rotation_model_info?.training_system_count ?? 0} systems · {result.rotation_model_info?.listed_adjacent_transition_count ?? 0} listed + {result.rotation_model_info?.assumed_cycle_wrap_count ?? 0} assumed links</span></div>
              {result.rotation_guidance?.length ? <div className="rotation-list">{result.rotation_guidance.map((system) => <article className="rotation-card" key={system.system}><div className="rotation-header"><div><h4>{system.system}</h4><p>{system.sowing_window_matches ? "Next crop for this month" : "Nearest upcoming documented crop"}: <strong>{system.next_crop}</strong><span> · {system.sowing_window}</span></p></div><span className="source-tag">{system.sowing_window_matches ? "WINDOW MATCH" : "NEAREST WINDOW"}</span></div><p className="model-reason">{system.match_note}{system.transition_basis === "assumed_cycle_wrap" ? " The previous-to-next link uses the model's repeating-cycle assumption." : ""}</p>{system.soil_texture_evidence_share != null && <p className="model-reason">The source soil table reports {system.soil_texture_evidence_share}% of this system in the {system.soil_texture_used_for_context} texture class. This is a system-level reference share, not a plot-specific soil-fit score.</p>}<div className="sequence">{system.sequence.map((step, index) => <div className="sequence-step" key={`${step.crop}-${index}`}><span>{String(index + 1).padStart(2, "0")}</span><strong>{step.crop}</strong><small>{step.sowing || "Sowing not listed"}</small></div>)}</div><div className="rotation-details"><details><summary>Practice details</summary><div className="practice-grid">{system.sequence.map((step, index) => <div key={`${step.crop}-${index}-detail`}><strong>{step.crop}</strong><span>Sowing: {step.sowing || "Not listed"}</span><span>Harvest: {step.harvest || "Not listed"}</span><span>Tillage: {step.tillage || "Not listed"}</span><span>Fertilizer: {step.fertilization || "Not listed"}</span><span>Irrigation: {step.irrigation || "Not listed"}</span></div>)}</div></details>{!!system.soil_profile && <details><summary>System soil profile</summary><div className="profile-grid">{[["pH", system.soil_profile.pH], ["EC", system.soil_profile.EC], ["Organic matter", system.soil_profile.OM_pct == null ? null : `${system.soil_profile.OM_pct}%`], ["Available P", system.soil_profile.available_P_mg_kg]].filter(([, value]) => value != null).map(([label, value]) => <span key={label}><small>{label}</small><strong>{value}</strong></span>)}</div></details>}{system.soil_suitability?.length > 0 && <details><summary>Soil suitability chart</summary><div className="suitability-chart">{system.soil_suitability.slice(0, 7).map((item, index) => { const share = Number.parseFloat(item.share_percent); return <div className="suitability-row" key={`${item.property}-${index}`}><span>{item.property} · {item.status}</span><ScoreBar score={Number.isFinite(share) ? share : null} label="reference share" /><strong>{item.share_percent}%</strong></div>; })}</div></details>}</div></article>)}</div> : <div className="no-match rotation-empty">The rotation model has no training sequences. Check the supplied CSV files, then run <code>python train_rotation_model.py</code>.</div>}
            </section>
            <div className="report-caution"><span>i</span><p><strong>Use this as a planning reference.</strong> The scores are not yield forecasts or probabilities. Confirm field conditions and practices with a local agriculture expert.</p></div>
          </>}
        </section>
      </main>
      <footer className="footer"><span>AGROVEX <i>·</i> Crop planning for Okara</span><span>Prototype decision support · Verify locally</span></footer>
    </div>
  );
}

export default App;
