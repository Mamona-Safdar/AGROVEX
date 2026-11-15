import React, { useEffect, useState } from "react";

const API_BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const SOIL_OPTIONS = ["Use location estimate", "Clay", "Silty clay", "Clay loam", "Silt loam", "Loam", "Sandy loam", "Sandy clay loam", "Sand", "Other / unsure"];
const IRRIGATION_OPTIONS = ["Canal / reliable", "Tube well", "Rain-fed / limited", "Not sure"];

function Icon({ name, size = 20 }) {
  const paths = {
    leaf: <><path d="M20 4c-8 0-14 4-14 11a5 5 0 0 0 5 5c7 0 11-6 9-16Z"/><path d="M4 21c3-5 7-8 12-11"/></>,
    home: <><path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-6v-7h-4v7H4a1 1 0 0 1-1-1z"/></>,
    chart: <><path d="M4 19V9m5 10V5m5 14v-7m5 7V3"/><path d="M2 21h20"/></>,
    sprout: <><path d="M12 21v-9m0 3c-5 0-8-3-8-8 5 0 8 3 8 8Zm0-3c0-5 3-8 8-8 0 5-3 8-8 8Z"/></>,
    soil: <><path d="M3 8c3-2 5 2 9 0s6-2 9 0M3 13c3-2 5 2 9 0s6-2 9 0M3 18c3-2 5 2 9 0s6-2 9 0"/></>,
    sun: <><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></>,
    pin: <><path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></>,
    arrow: <><path d="M5 12h14m-6-6 6 6-6 6"/></>,
    check: <path d="m5 12 4 4L19 6"/>,
    water: <><path d="M12 3s-6 7-6 11a6 6 0 0 0 12 0c0-4-6-11-6-11Z"/><path d="M9 15a3 3 0 0 0 3 3"/></>,
  };
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name] || paths.leaf}</svg>;
}

function ColorBar({ value, tone = "green", label = "screening index" }) {
  const score = value == null ? 0 : Math.max(0, Math.min(100, Number(value)));
  return <div className={`color-bar tone-${tone}`} role="img" aria-label={value == null ? `${label} not scored` : `${label}: ${Math.round(score)} percent`}><span style={{ width: `${score}%` }} /></div>;
}

function CropComparisonChart({ crops }) {
  const metrics = [
    { key: "score", title: "Overall fit", tone: "green" },
    { key: "climate_fit", title: "Climate", tone: "blue" },
    { key: "soil_fit", title: "Soil", tone: "gold" },
  ];
  return <div className="chart-viewport"><div className="chart-legend">{metrics.map((metric) => <span key={metric.key}><i className={`legend-dot tone-${metric.tone}`} />{metric.title}</span>)}</div><div className="comparison-chart" role="group" aria-label="Crop screening comparison chart">
    <div className="chart-axis"><span>Crop option</span>{metrics.map((metric) => <span key={metric.key}>{metric.title}</span>)}</div>
    {crops.map((crop, index) => <div className={`chart-row ${index === 0 ? "chart-row-best" : ""}`} key={`${crop.crop}-${crop.calendar_entry}`}><div className="chart-crop"><span className="chart-rank">{String(index + 1).padStart(2, "0")}</span><strong>{crop.crop}</strong>{index === 0 && <span className="chart-top-tag">TOP</span>}</div>{metrics.map((metric) => { const value = crop[metric.key]; return <div className="chart-value" key={metric.key}>{value == null ? <span className="chart-na">Not scored</span> : <><ColorBar value={value} tone={metric.tone} label={metric.title} /><b>{Math.round(value)}%</b></>}</div>; })}</div>)}
  </div></div>;
}

function FieldBackdrop() {
  return <div className="field-backdrop" aria-hidden="true"><div className="backdrop-sun"><Icon name="sun" size={24} /></div><div className="backdrop-hill hill-a"/><div className="backdrop-hill hill-b"/><div className="backdrop-furrow furrow-a"/><div className="backdrop-furrow furrow-b"/><div className="backdrop-furrow furrow-c"/><div className="backdrop-globe"><span/><i/><b/></div></div>;
}

function App() {
  const [form, setForm] = useState({ location_id: "", planting_month: "November", soil_texture: "Use location estimate", irrigation: "Not sure", soil_tested: false, previous_crop: "" });
  const [locations, setLocations] = useState([]);
  const [placeSearchQuery, setPlaceSearchQuery] = useState("");
  const [placeSearchResults, setPlaceSearchResults] = useState([]);
  const [searchingPlaces, setSearchingPlaces] = useState(false);
  const [selectingPlace, setSelectingPlace] = useState(false);
  const [pipelineNotice, setPipelineNotice] = useState("");
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [apiReady, setApiReady] = useState(false);
  const [activeSection, setActiveSection] = useState("planner");

  useEffect(() => {
    Promise.all([
      fetch(`${API_BASE}/api/health`).then((response) => { if (!response.ok) throw new Error("API unavailable"); return response.json(); }),
      fetch(`${API_BASE}/api/locations`).then((response) => { if (!response.ok) throw new Error("Locations unavailable"); return response.json(); }),
    ]).then(([, payload]) => {
      const availableLocations = payload.locations || [];
      setApiReady(true);
      setLocations(availableLocations);
      setForm((current) => ({ ...current, location_id: current.location_id || availableLocations[0]?.location_id || "" }));
    }).catch(() => setApiReady(false));
  }, []);

  const update = (key, value) => {
    setForm((current) => ({ ...current, [key]: value }));
    if (key === "location_id") setResult(null);
  };
  const ranked = result?.recommendations ?? [];
  const topPick = ranked[0];
  const selectedLocation = locations.find((item) => item.location_id === form.location_id);
  const navItems = [
    { id: "planner", label: "Field planner", icon: "home", target: "planner" },
    { id: "crops", label: "Crop comparison", icon: "chart", target: result ? "crop-results" : "field-report" },
    { id: "rotations", label: "Rotation explorer", icon: "sprout", target: result ? "rotation-results" : "field-report" },
    { id: "soil", label: "Soil insights", icon: "soil", target: result ? "rotation-results" : "field-report" },
  ];

  async function handleSubmit(event) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const response = await fetch(`${API_BASE}/api/recommend`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(form) });
      const payload = await response.json();
      if (!response.ok) {
        const detail = typeof payload.detail === "string" ? payload.detail : "We could not prepare your field report.";
        if (/import openpyxl|openpyxl/i.test(detail)) throw new Error("Please restart the API from the latest project files. It reads the supplied CSV datasets.");
        throw new Error(detail);
      }
      setResult(payload);
      setApiReady(true);
      setActiveSection("crops");
      requestAnimationFrame(() => document.getElementById("field-report")?.scrollIntoView({ behavior: "smooth", block: "start" }));
    } catch (requestError) { setError(requestError.message || "Could not reach the recommendation service."); }
    finally { setLoading(false); }
  }

  async function searchPlaces(event) {
    event.preventDefault();
    setSearchingPlaces(true);
    setError("");
    setPipelineNotice("");
    setPlaceSearchResults([]);
    const controller = new AbortController();
    // Public geocoder DNS can be slow on a first lookup; keep the request alive
    // long enough for the API's network lookup while still bounding the wait.
    const timeout = window.setTimeout(() => controller.abort(), 35000);
    try {
      const response = await fetch(`${API_BASE}/api/locations/search`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: placeSearchQuery }),
        signal: controller.signal,
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || "Place search is unavailable.");
      setPlaceSearchResults(payload.results || []);
      if (!(payload.results || []).length) setPipelineNotice("No matching town or administrative place was found.");
    } catch (searchError) {
      const message = searchError.name === "AbortError"
        ? "Map search did not respond within 35 seconds. Check the API connection and try again."
        : (searchError.message || "Could not search for that place.");
      setError(message);
    } finally {
      window.clearTimeout(timeout);
      setSearchingPlaces(false);
    }
  }

  async function selectPlace(place) {
    setSelectingPlace(true);
    setError("");
    setPipelineNotice("Registering this place and collecting its climate history…");
    try {
      const response = await fetch(`${API_BASE}/api/locations/select`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ selection_token: place.selection_token }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || "Could not prepare data for this place.");
      const selected = payload.location;
      setLocations((current) => [selected, ...current.filter((item) => item.location_id !== selected.location_id)]);
      setForm((current) => ({ ...current, location_id: selected.location_id, soil_texture: "Use location estimate" }));
      setResult(null);
      setPlaceSearchResults([]);
      const collection = payload.collection || {};
      const climateSource = collection.sources?.find((source) => source.source_id === "nasa_power_daily");
      const statusText = collection.status === "already_available"
        ? "climate data is already available"
        : `climate pipeline ${climateSource?.status || collection.status}${collection.date_range ? ` for ${collection.date_range}` : ""}`;
      setPipelineNotice(`${selected.label}: ${statusText}. ${climateSource?.message || payload.coordinate_basis}`);
    } catch (selectionError) { setPipelineNotice(""); setError(selectionError.message || "Could not select that place."); }
    finally { setSelectingPlace(false); }
  }

  return <div className="dashboard-shell">
    <aside className="sidebar">
      <a className="brand" href="#top" aria-label="AGROVEX home"><span className="brand-mark"><Icon name="leaf" size={26}/></span><span><b>AGROVEX</b><small>SMARTER FARMS. GREENER TOMORROW.</small></span></a>
      <div className="side-caption">FIELD WORKSPACE</div>
      <nav className="side-nav" aria-label="Dashboard sections">{navItems.map((item) => <a key={item.id} href={`#${item.target}`} className={activeSection === item.id ? "active" : ""} onClick={() => setActiveSection(item.id)}><Icon name={item.icon} size={19}/><span>{item.label}</span>{item.id === "planner" && <i className="nav-arrow">›</i>}</a>)}</nav>
      <div className="sidebar-spacer" />
      <div className="field-note-card"><span className="note-leaf"><Icon name="leaf" size={20}/></span><b>Field-first guidance</b><p>Use local knowledge alongside these seasonal references.</p><a href="#about" onClick={() => setActiveSection("soil")}>About this report <span>↗</span></a></div>
      <div className="sidebar-foot"><span>AGROVEX</span><small>{selectedLocation?.label || "Registered agricultural location"}</small></div>
    </aside>

    <main id="top" className="dashboard-main">
      <header className="dashboard-topline"><div className="mobile-brand"><span className="brand-mark"><Icon name="leaf" size={21}/></span><b>AGROVEX</b></div><div className="topline-spacer"/><span className={`service-status ${apiReady ? "online" : ""}`}><i/>{apiReady ? "Service ready" : "Service offline"}</span><span className="location-pill"><Icon name="pin" size={16}/> {selectedLocation?.label || "Select location"}</span></header>

      <div className="dashboard-content">
        <section className="dashboard-hero">
          <FieldBackdrop/>
          <div className="hero-overline"><span className="live-dot"/> CLIMATE-SMART CROP PLANNING</div>
          <h1>Explore. Compare. <span>Plan for a greener future.</span></h1>
          <p>Field-friendly crop and rotation references, shaped around the selected location and planting season.</p>
          <div className="hero-tagline"><span>✦</span> Better decisions start with your field.</div>
        </section>

        <section className="stat-grid" aria-label="Planning summary">
          <article className="stat-card stat-current"><span className="stat-icon"><Icon name="sprout" size={25}/></span><div><small>{topPick ? "TOP CROP MATCH" : "YOUR NEXT SEASON"}</small><strong>{topPick?.crop || "Ready to plan"}</strong><span>{topPick ? `For ${result.planting_month} planting` : "Enter your field details below"}</span></div></article>
          <article className="stat-card stat-climate"><span className="stat-icon"><Icon name="sun" size={25}/></span><div><small>CLIMATE SCREEN</small><strong>{topPick?.climate_fit == null ? "Seasonal" : `${Math.round(topPick.climate_fit)}% fit`}</strong><span>{topPick ? "Reference temperature range" : "Based on local monthly normals"}</span></div></article>
          <article className="stat-card stat-soil"><span className="stat-icon"><Icon name="soil" size={25}/></span><div><small>SOIL CONTEXT</small><strong>{result?.soil_texture_used || "Field-aware"}</strong><span>{result ? "Texture used in crop screening" : "Estimate or select your texture"}</span></div></article>
          <article className="stat-card stat-rotation"><span className="stat-icon"><Icon name="chart" size={25}/></span><div><small>ROTATION REFERENCES</small><strong>{result ? (result.reference_availability?.rotation ? `${result.rotation_guidance?.length ?? 0} options` : "Not mapped") : "Location-based"}</strong><span>{result ? (result.reference_availability?.rotation ? "Regional reference sequences" : "Unavailable for this region") : "Depends on selected region"}</span></div></article>
        </section>

        <form id="planner" className="field-form dashboard-panel" onSubmit={handleSubmit}>
          <div className="panel-heading"><div className="panel-title-icon"><Icon name="home" size={19}/></div><div><span className="panel-kicker">YOUR FIELD</span><h2>Let’s plan your season</h2><p>Share a few details to get a tailored crop and rotation report.</p></div><span className="required-note">* Required</span></div>
          <div className="form-grid">
            <div className="input-group location-picker">
              <label className="label-heading" htmlFor="place-search"><i className="field-icon"><Icon name="pin" size={17}/></i>Choose a place<b>*</b></label>
              <div className="location-search-row">
                <input id="place-search" type="search" placeholder="City or district, country" value={placeSearchQuery} onChange={(event) => setPlaceSearchQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") searchPlaces(event); }} maxLength={120}/>
                <button type="button" onClick={searchPlaces} disabled={searchingPlaces || selectingPlace || placeSearchQuery.trim().length < 3}>{searchingPlaces ? "Searching map…" : "Search"}</button>
              </div>
              {placeSearchResults.length > 0 && <div className="location-search-results" role="listbox" aria-label="Place search results">{placeSearchResults.map((place) => <button type="button" role="option" key={place.selection_token} onClick={() => selectPlace(place)} disabled={selectingPlace}><strong>{place.label}</strong><small>{place.place_type} · {place.latitude}, {place.longitude}</small></button>)}</div>}
              {selectedLocation && <small className="selected-location">Selected: {selectedLocation.label}</small>}
              {pipelineNotice && <small className="pipeline-notice" role="status">{pipelineNotice}</small>}
              <small className="osm-attribution">Place search data © OpenStreetMap contributors, ODbL 1.0.</small>
            </div>
            <label className="input-group"><span className="label-heading"><i className="field-icon icon-month">◷</i>When do you plan to sow?<b>*</b></span><select value={form.planting_month} onChange={(event) => update("planting_month", event.target.value)} required>{MONTHS.map((month) => <option key={month}>{month}</option>)}</select><small>Choose your expected planting month.</small></label>
            <label className="input-group"><span className="label-heading"><i className="field-icon icon-soil"><Icon name="soil" size={17}/></i>What is your soil like?</span><select value={form.soil_texture} onChange={(event) => update("soil_texture", event.target.value)}>{SOIL_OPTIONS.map((soil) => <option key={soil}>{soil}</option>)}</select><small>Use the location estimate when reviewed soil data is available.</small></label>
            <label className="input-group"><span className="label-heading"><i className="field-icon icon-crop"><Icon name="sprout" size={17}/></i>What grew here last? <small className="optional">Optional</small></span><input type="text" placeholder="For example, rice or cotton" maxLength={80} value={form.previous_crop} onChange={(event) => update("previous_crop", event.target.value)}/><small>Helps find a relevant rotation sequence.</small></label>
          </div>
          <details className="more-inputs"><summary><span className="advanced-icon"><Icon name="water" size={18}/></span><span><b>More field details</b><small>Optional · Add irrigation and soil-test context</small></span><i className="detail-chevron">⌄</i></summary><div className="advanced-fields"><label className="input-group"><span>How reliable is your irrigation?</span><select value={form.irrigation} onChange={(event) => update("irrigation", event.target.value)}>{IRRIGATION_OPTIONS.map((choice) => <option key={choice}>{choice}</option>)}</select></label><label className="soil-check"><input type="checkbox" checked={form.soil_tested} onChange={(event) => update("soil_tested", event.target.checked)}/><span className="check-box"><Icon name="check" size={14}/></span><span><b>I have a recent soil test</b><small>We’ll note this in your report.</small></span></label><p className="advanced-note">Irrigation and soil-test status add context but are not used to calculate the crop screening index.</p></div></details>
          {error && <div className="error-message" role="alert"><strong>We couldn’t prepare your report</strong><span>{error}</span></div>}
          <div className="form-actions"><p><Icon name="leaf" size={15}/>Your field details stay in this session.</p><button className="primary-button" type="submit" disabled={loading || selectingPlace || !form.location_id || !apiReady}>{selectingPlace ? "Collecting location data…" : loading ? "Preparing your report…" : "Explore crop options"}<span><Icon name="arrow" size={18}/></span></button></div>
        </form>

        <section id="field-report" className="report dashboard-panel" aria-live="polite">
          {!result ? <div className="report-empty"><div className="empty-icon"><Icon name="chart" size={27}/></div><div><span className="panel-kicker">YOUR FIELD REPORT</span><h2>Your recommendations will appear here</h2><p>Submit the field details to see crop comparisons, seasonal references, and rotation ideas.</p></div><div className="empty-glow"/></div> : <>
            <div className="report-heading"><div><span className="panel-kicker"><i className="report-dot"/> SEASON REPORT · {result.planting_month.toUpperCase()}</span><h2>Your crop planning overview</h2><p><span>{result.location}</span><i/> <span>{result.soil_texture_used} soil</span></p></div><span className="report-count"><b>{ranked.length}</b> crop {ranked.length === 1 ? "option" : "options"}</span></div>
            <p className="reference-scope">Crop references: {result.crop_reference_scope || "not mapped"} · Rotation references: {result.rotation_reference_scope || "not mapped"}</p>
            {topPick ? <article className="recommendation-card"><div className="recommendation-label"><span className="best-pill"><Icon name="check" size={14}/> {topPick.score == null ? "CALENDAR CANDIDATE" : "BEST SCREENING MATCH"}</span><span className="index-note">Helpful starting point · not a yield promise</span></div><div className="recommendation-main"><div><span className="crop-kicker">{topPick.score == null ? "CANDIDATE FOR" : "TOP MATCH FOR"} {result.planting_month.toUpperCase()}</span><h3>{topPick.crop}</h3><p>Listed in the source crop calendar for your selected month.</p></div><div className="score-number"><strong>{topPick.score == null ? "—" : Math.round(topPick.score)}<small>{topPick.score == null ? "" : "%"}</small></strong><span>SCREENING<br/>INDEX</span></div></div><div className="feature-metrics"><div className="feature-metric climate-metric"><span className="metric-icon"><Icon name="sun" size={19}/></span><div><small>Climate fit</small><strong>{topPick.climate_fit == null ? "Not scored" : `${Math.round(topPick.climate_fit)}%`}</strong></div></div><div className="feature-metric soil-metric"><span className="metric-icon"><Icon name="soil" size={19}/></span><div><small>Soil fit</small><strong>{topPick.soil_fit == null ? "Not scored" : `${Math.round(topPick.soil_fit)}%`}</strong></div></div><div className="feature-metric season-metric"><span className="metric-icon"><Icon name="sprout" size={19}/></span><div><small>Planting window</small><strong>{result.planting_month}</strong></div></div></div><details className="evidence"><summary>How did we choose this match?</summary><ul>{topPick.reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul></details></article> : <div className="no-match"><div className="no-match-icon"><Icon name="sun" size={23}/></div><div><strong>{result.reference_availability?.crop === false ? "Crop references are not configured for this location" : `No crop is listed for sowing in ${result.planting_month}`}</strong><p>{result.reference_availability?.crop === false ? "Regional crop timing or crop screening data has not been mapped to this location. Choose a location with supported regional references or add locally verified data." : "The mapped calendar has no crop listed for sowing in this month. Try another planting month or ask a local agriculture expert about other options."}</p></div></div>}

            {ranked.length > 0 && <section id="crop-results" className="report-section chart-section"><div className="section-heading"><div><span className="panel-kicker">CROP COMPARISON</span><h3>See how the options compare</h3><p>Compare the overall index with climate and soil references.</p></div><span className="chart-count">Top {Math.min(ranked.length, 6)}</span></div><CropComparisonChart crops={ranked.slice(0, 6)}/></section>}

            <section id="rotation-results" className="report-section rotations-section"><div className="section-heading"><div><span className="panel-kicker">ROTATION EXPLORER</span><h3>Plan beyond one season</h3><p>Sequences and field practices from the supplied reference data.</p></div><span className="model-count"><Icon name="sprout" size={16}/> {result.rotation_model_info?.training_system_count ?? 0} systems</span></div>
              {result.rotation_guidance?.length ? <div className="rotation-list">{result.rotation_guidance.map((system, index) => <article className={`rotation-card rotation-card-${index % 3}`} key={system.system}><div className="rotation-header"><div><span className="rotation-overline">ROTATION OPTION {String(index + 1).padStart(2, "0")}</span><h4>{system.system}</h4><p>{system.sowing_window_matches ? "Next crop for this month" : "Nearest upcoming sowing window"}: <strong>{system.next_crop}</strong><span> · {system.sowing_window}</span></p></div><span className={`source-tag ${system.sowing_window_matches ? "tag-match" : "tag-nearest"}`}><i/>{system.sowing_window_matches ? "Window match" : "Closest season"}</span></div><p className="model-reason">{system.match_note}{system.transition_basis === "assumed_cycle_wrap" ? " This link follows an assumed repeating cycle." : ""}</p>{system.soil_texture_evidence_share != null && <div className="texture-note"><span className="texture-note-icon"><Icon name="soil" size={16}/></span><span><b>{system.soil_texture_evidence_share}%</b> of this reference system is listed as {system.soil_texture_used_for_context} texture. <small>This is a system summary, not a test of your plot.</small></span></div>}<div className="sequence-label"><span>THE CROP SEQUENCE</span><span>{system.sequence.length} stages</span></div><div className="sequence">{system.sequence.map((step, stepIndex) => <div className="sequence-step" key={`${step.crop}-${stepIndex}`}><span className="sequence-number">{String(stepIndex + 1).padStart(2, "0")}</span><strong>{step.crop}</strong><small>{step.sowing || "Sowing date not listed"}</small></div>)}</div><div className="rotation-details"><details><summary>Field practice notes</summary><div className="practice-grid">{system.sequence.map((step, stepIndex) => <div key={`${system.system}-${step.crop}-${stepIndex}-detail`}><strong>{step.crop}</strong><span>Sowing: {step.sowing || "Not listed"}</span><span>Harvest: {step.harvest || "Not listed"}</span><span>Tillage: {step.tillage || "Not listed"}</span><span>Fertilizer: {step.fertilization || "Not listed"}</span><span>Irrigation: {step.irrigation || "Not listed"}</span></div>)}</div></details>{!!system.soil_profile && <details><summary>System soil statistics</summary><div className="profile-grid">{[["pH", system.soil_profile.pH], ["EC", system.soil_profile.EC], ["Organic matter", system.soil_profile.OM_pct == null ? null : `${system.soil_profile.OM_pct}%`], ["Available P", system.soil_profile.available_P_mg_kg]].filter(([, value]) => value != null).map(([label, value]) => <span key={label}><small>{label}</small><strong>{value}</strong></span>)}</div></details>}{system.soil_suitability?.length > 0 && <details><summary>Soil profile chart</summary><div className="suitability-chart">{system.soil_suitability.slice(0, 7).map((item, chartIndex) => { const share = Number.parseFloat(item.share_percent); return <div className="suitability-row" key={`${item.property}-${chartIndex}`}><span>{item.property} · {item.status}</span><ColorBar value={Number.isFinite(share) ? share : null} tone={chartIndex % 2 ? "blue" : "green"} label="Reference share"/><strong>{item.share_percent}%</strong></div>; })}</div></details>}</div></article>)}</div> : <div className="no-match rotation-empty"><div className="no-match-icon"><Icon name="sprout" size={22}/></div><div><strong>{result.reference_availability?.rotation ? "No rotation sequence is available for this month" : "Rotation references are not mapped for this location"}</strong><p>{result.reference_availability?.rotation ? "Try another planting month or previous crop." : "No regional rotation CSV is mapped to this location. Add a local sequence dataset before generating rotation guidance."}</p></div></div>}
            </section>
            <div id="about" className="report-caution"><span className="caution-icon">i</span><p><strong>Use this report as a planning guide.</strong> Crop screening scores are not probabilities or yield forecasts. Rotation suggestions come from a small reference dataset. Confirm soil, water, market, and variety details with a local agriculture expert.</p></div>
            <details className="evidence source-evidence"><summary>Data sources, data types, and verification status</summary><ul>{(result.data_provenance ?? []).map((source) => <li key={source.dataset}><strong>{source.dataset} · {source.source_name}:</strong> {source.data_type} {source.temporal_basis} {source.spatial_basis} Verification: {source.verification_status}{source.source_urls?.map((url) => <span key={url}> <a href={url} target="_blank" rel="noreferrer">Source ↗</a></span>)}</li>)}{(result.warnings ?? []).map((warning, index) => <li key={`warning-${index}`}>{warning}</li>)}</ul></details>
          </>}
        </section>
      </div>
    </main>
  </div>;
}

export default App;
