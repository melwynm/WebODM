import React from 'react';
import ReactDOM from 'ReactDOM';
import PropTypes from 'prop-types';
import './TerrainPanel.scss';
import Utils from 'webodm/classes/Utils';
import Workers from 'webodm/classes/Workers';
import { _, interpolate } from 'webodm/classes/gettext';
import { unitSystem } from 'webodm/classes/Units';
import $ from 'jquery';
import L from 'leaflet';
import ProfileChart from './ProfileChart';
import { comparable, heightLayers, parseMeters, profileCSV, comparisonCSV } from './terrain';

const SETTINGS = ['overlay', 'layer', 'surface', 'heights', 'offset', 'tolerance'];

// Elevation profile along a line, or comparison of an area with a design
export default class TerrainPanel extends React.Component {
  static propTypes = {
    map: PropTypes.object.isRequired,
    feature: PropTypes.object.isRequired, // measurement on the map
    task: PropTypes.object.isRequired,
    projectId: PropTypes.oneOfType([PropTypes.number, PropTypes.string]),
    onClose: PropTypes.func.isRequired
  }

  constructor(props){
    super(props);

    this.area = props.feature instanceof L.Polygon;
    this.run = 0;

    let saved = {};
    try{
      saved = JSON.parse(localStorage.getItem(this.storageKey())) || {};
    }catch(e){ /* not saved yet */ }

    this.state = Object.assign({
      overlay: "",
      layer: "",
      surface: "dsm",
      heights: "same",
      offset: "0",
      tolerance: "0.05"
    }, saved, {
      overlays: null, // loading
      busy: false,
      result: null,
      error: ""
    });
  }

  storageKey = () => `measure_design_${this.props.projectId}`;

  componentDidMount(){
    this.props.feature.on('remove', this.props.onClose);

    this.overlaysRequest = $.getJSON(`/api/projects/${this.props.projectId}/design-overlays/`)
      .done(overlays => this.setOverlays(comparable(overlays)))
      .fail(() => this.setOverlays([])); // such as on a public map
  }

  componentWillUnmount(){
    this.unmounted = true;
    this.run++;
    clearTimeout(this.timer);
    this.overlaysRequest.abort();
    this.props.feature.off('remove', this.props.onClose);
    this.showImage(null);
    this.handleHover(null);
  }

  setOverlays(overlays){
    if (this.unmounted) return;
    const known = overlays.find(o => String(o.id) === String(this.state.overlay));
    const overlay = known || (this.area ? overlays[0] : null);
    const layer = heightLayers(overlay).some(l => l.name === this.state.layer) ? this.state.layer : "";
    this.setState({ overlays, overlay: overlay ? String(overlay.id) : "", layer }, this.compute);
  }

  currentOverlay(){
    return (this.state.overlays || []).find(o => String(o.id) === this.state.overlay);
  }

  set = (values, delay = 0) => {
    this.setState(values, () => {
      const settings = {};
      SETTINGS.forEach(key => { settings[key] = this.state[key]; });
      localStorage.setItem(this.storageKey(), JSON.stringify(settings));

      clearTimeout(this.timer);
      this.timer = setTimeout(this.compute, delay);
    });
  }

  compute = () => {
    const { task, feature } = this.props;
    const { overlay, layer, surface, heights } = this.state;
    const offset = parseMeters(this.state.offset);
    const tolerance = parseMeters(this.state.tolerance);
    const run = ++this.run; // answers of earlier requests are ignored

    if (this.area && !overlay){
      this.setState({ busy: false, result: null });
      return;
    }
    if (offset === null || tolerance === null || tolerance < 0){
      this.setState({ busy: false, error: _("Enter a number of meters.") });
      return;
    }

    const data = { geometry: feature.toGeoJSON(14).geometry, survey_heights: heights, offset };
    if (overlay) Object.assign(data, { overlay: parseInt(overlay, 10), layer });
    if (this.area) Object.assign(data, { surface, tolerance });

    const finish = (error, result) => {
      if (run !== this.run) return;
      this.setState({ busy: false, error: error || "", result: error ? null : result });
      this.showImage(error ? null : result.image);
      if (!error) this.showFeature();
    };

    this.setState({ busy: true, error: "" });
    $.ajax({
      type: 'POST',
      url: `/api/plugins/measure/task/${task.id}/${this.area ? 'design/compare' : 'profile'}`,
      data: JSON.stringify(data),
      contentType: 'application/json'
    }).done(response => {
      if (!response.celery_task_id){
        finish(response.error || _("Cannot compute this."));
        return;
      }
      Workers.waitForCompletion(response.celery_task_id, error => {
        if (run !== this.run) return;
        if (error) finish(String(error));
        else Workers.getOutput(response.celery_task_id, (error, result) => {
          finish(error ? (typeof error === 'string' ? error : _("Cannot compute this.")) : null, result);
        });
      });
    }).fail(xhr => finish(Utils.responseError(xhr, _("Cannot compute this."))));
  }

  // The panel covers the bottom of the map: move the measurement above it, once
  showFeature(){
    if (this.featureShown) return;
    this.featureShown = true;

    const { map, feature } = this.props;
    const height = this.dom ? this.dom.offsetHeight : 0;
    if (height > map.getSize().y * 0.7) return; // no room left
    map.fitBounds(feature.getBounds(), { paddingTopLeft: [20, 20], paddingBottomRight: [20, height + 30], maxZoom: map.getZoom() });
  }

  // Cut and fill colors on the map
  showImage(image){
    if (this.image) this.image.remove();
    this.image = image ? L.imageOverlay(image.url, image.bounds, { interactive: false, className: 'design-difference' }).addTo(this.props.map) : null;
    if (this.image) this.image.bringToBack();
  }

  // Position of the pointer in the profile, on the map
  handleHover = index => {
    if (this.marker){
      this.marker.remove();
      this.marker = null;
    }
    const { result } = this.state;
    if (index === null || !result || !result.positions) return;
    const [lng, lat] = result.positions[index];
    this.marker = L.circleMarker([lat, lng], { radius: 7, weight: 3, color: '#ffffff', fillColor: '#0f172a', fillOpacity: 1, interactive: false }).addTo(this.props.map);
  }

  handleExport = e => {
    e.preventDefault();
    const { result, layer, surface, heights, offset } = this.state;
    const overlay = this.currentOverlay();
    if (this.area) Utils.saveAs(comparisonCSV(result, {
      survey: this.props.task.name, design: overlay ? overlay.name : "", layer, surface, heights, offset: parseMeters(offset)
    }), "design-comparison.csv");
    else Utils.saveAs(profileCSV(result), "elevation-profile.csv");
  }

  renderWarning = code => {
    const { result } = this.state;
    const gap = Math.abs(result.median).toFixed(1);
    const fix = (heights, label) => <button type="button" className="btn btn-default btn-sm" onClick={() => this.set({ heights })}>{label}</button>;

    switch(code){
      case 'gps_heights': return (<p key={code}>{interpolate(_("Half of this area is %(gap)s m or more from the design. GPS heights and heights above sea level differ by %(undulation)s m here, so the survey may have GPS heights."), { gap, undulation: Math.abs(result.undulation).toFixed(1) })} {fix('gps', _("The survey has GPS heights"))}</p>);
      case 'sea_level_heights': return (<p key={code}>{_("The survey already seems to have heights above sea level.")} {fix('same', _("Do not convert the survey"))}</p>);
      case 'different_reference': return (<p key={code}>{_("The survey and the design are far apart. Their heights probably start from different levels: check with a point of known height, then raise or lower the design.")}</p>);
      case 'several_surfaces': return (<p key={code}>{_("This design has several surfaces on top of each other. Choose the layer to compare with.")}</p>);
      case 'partly_covered': return (<p key={code}>{interpolate(_("Only %(percent)s% of the area has both survey and design heights. The rest is not counted."), { percent: Math.floor(result.coverage * 100) })}</p>);
      case 'design_not_here': return (<p key={code}>{_("The design has no heights along this line.")}</p>);
      default: return null;
    }
  }

  renderComparison(){
    const { result } = this.state;
    const us = unitSystem();
    const height = v => us.elevation(v).toString({ precision: 2 });

    return (<div>
      <div className="figures">
        <div><span>{_("To cut")}</span><strong>{us.volume(result.cut).toString({ precision: 1 })}</strong><small>{us.area(result.cut_area).toString({ precision: 2 })}</small></div>
        <div><span>{_("To fill")}</span><strong>{us.volume(result.fill).toString({ precision: 1 })}</strong><small>{us.area(result.fill_area).toString({ precision: 2 })}</small></div>
        <div><span>{_("Net (cut minus fill)")}</span><strong>{us.volume(result.net).toString({ precision: 1 })}</strong><small>{interpolate(_("%(area)s at level"), { area: us.area(result.level_area).toString({ precision: 2 }) })}</small></div>
      </div>
      <div className="difference-legend">
        <span>{interpolate(_("Fill %(height)s or more"), { height: height(result.image.limit) })}</span>
        <i></i>
        <span>{interpolate(_("Cut %(height)s or more"), { height: height(result.image.limit) })}</span>
      </div>
      <p className="note">
        {interpolate(_("Highest point %(highest)s, lowest point %(lowest)s from the design."), { highest: height(result.highest), lowest: height(result.lowest) })}
        {result.source === 'points' ? " " + _("The design surface is interpolated between its lines and points.") : ""}
      </p>
    </div>);
  }

  render(){
    const { overlays, overlay, layer, surface, heights, offset, tolerance, busy, result, error } = this.state;
    const current = this.currentOverlay();
    const layers = heightLayers(current);
    const ready = overlays !== null;
    const noDesign = ready && overlays.length === 0;

    return (<div className="terrain-panel" ref={dom => { this.dom = dom; }} role="region" aria-label={this.area ? _("Compare with design") : _("Elevation profile")}>
      <header>
        <h4>{this.area ? _("Compare with design") : _("Elevation profile")}</h4>
        <span className="task-name">{this.props.task.name}</span>
        {busy && <i className="fa fa-cog fa-spin fa-fw" role="status" aria-label={_("computing…")}></i>}
        {result && !busy && <a href="#" onClick={this.handleExport}><i className="fa fa-download"></i> CSV</a>}
        <button type="button" className="close-panel" onClick={this.props.onClose} title={_("Close")} aria-label={_("Close")}><i className="fa fa-times"></i></button>
      </header>

      {noDesign && this.area && <p>{_("This project has no design with heights. Add one with the + button of the map: a DXF with a surface, contour lines or points that have heights.")}</p>}

      {ready && !(noDesign && this.area) && <div className="settings">
        {!noDesign && <label><span>{_("Design")}</span>
          <select className="form-control" value={overlay} onChange={e => this.set({ overlay: e.target.value, layer: "" })}>
            {!this.area && <option value="">{_("None")}</option>}
            {overlays.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
        </label>}
        {layers.length > 1 && <label><span>{_("Layer")}</span>
          <select className="form-control" value={layer} onChange={e => this.set({ layer: e.target.value })}>
            <option value="">{_("All layers")}</option>
            {layers.map(l => <option key={l.name} value={l.name}>{`${l.name} (${l.min_height} – ${l.max_height} m)`}</option>)}
          </select>
        </label>}
        {this.area && <label><span>{_("Survey")}</span>
          <select className="form-control" value={surface} onChange={e => this.set({ surface: e.target.value })}>
            <option value="dsm">{_("Surface (DSM)")}</option>
            <option value="dtm">{_("Ground (DTM)")}</option>
          </select>
        </label>}
        {(current || !this.area) && <label title={_("GPS heights start from the ellipsoid, designs from sea level: the survey is then converted with the EGM96 geoid. Surveys with ground control points usually have the heights of these points.")}><span>{_("Survey heights")}</span>
          <select className="form-control" value={heights} onChange={e => this.set({ heights: e.target.value })}>
            <option value="same">{current ? _("Same as the design") : _("As in the survey")}</option>
            <option value="gps">{_("GPS, convert to sea level")}</option>
          </select>
        </label>}
        {current && <label title={_("Use it when the design starts from another level, such as a local datum. Negative to lower it.")}><span>{_("Raise design (m)")}</span>
          <input type="number" step="0.01" className="form-control" value={offset} onChange={e => this.set({ offset: e.target.value }, 600)} />
        </label>}
        {this.area && <label title={_("Smaller height differences are survey noise, not earth to move")}><span>{_("Ignore up to (m)")}</span>
          <input type="number" step="0.01" min="0" className="form-control" value={tolerance} onChange={e => this.set({ tolerance: e.target.value }, 600)} />
        </label>}
      </div>}

      {error && <p className="panel-error" role="alert">{error}</p>}
      {result && result.warnings.length > 0 && <div className="warnings"><i className="fa fa-exclamation-triangle"></i><div>{result.warnings.map(this.renderWarning)}</div></div>}
      {result && <div className={busy ? "is-stale" : ""}>
        {this.area ? this.renderComparison() : <ProfileChart profile={result} onHover={this.handleHover} />}
      </div>}
      {!result && !error && !noDesign && <p>{_("computing…")}</p>}
      {!result && !error && noDesign && !this.area && <p>{_("computing…")}</p>}
      {result && current && heights === 'same' && Math.abs(result.undulation) >= 0.5 && <p className="note">{interpolate(_("The survey and the design are taken to have the same height reference. If the survey has GPS heights, choose it above: the difference is %(undulation)s m here."), { undulation: Math.abs(result.undulation).toFixed(2) })}</p>}
      {result && heights === 'gps' && <p className="note">{interpolate(_("Survey heights converted to sea level with the EGM96 geoid (%(undulation)s m here)."), { undulation: result.undulation.toFixed(2) })}</p>}
    </div>);
  }
}

// One panel at a time, at the bottom of the map
let opened = null;

export function closeTerrainPanel(){
  if (!opened) return;
  const { container } = opened;
  opened = null;
  ReactDOM.unmountComponentAtNode(container);
  container.remove();
}

export function openTerrainPanel(props){
  closeTerrainPanel();

  const container = L.DomUtil.create('div', 'terrain-panel-container', props.map.getContainer());
  L.DomEvent.disableClickPropagation(container);
  L.DomEvent.disableScrollPropagation(container);
  // The map moves with the arrow keys
  L.DomEvent.on(container, 'keydown', L.DomEvent.stopPropagation);

  opened = { container, feature: props.feature };
  opened.panel = ReactDOM.render(<TerrainPanel {...props} onClose={closeTerrainPanel} />, container);
}

// After the points of a measurement were changed
export function refreshTerrainPanel(feature){
  if (opened && opened.feature === feature) opened.panel.compute();
}
