import React from 'react';
import PropTypes from 'prop-types';
import './MeasurePopup.scss';
import Utils from 'webodm/classes/Utils';
import Workers from 'webodm/classes/Workers';
import { _, interpolate } from 'webodm/classes/gettext';
import { systems, unitSystem, getUnitSystem } from 'webodm/classes/Units';
import $ from 'jquery';
import L from 'leaflet';
import { PointEditor, measure } from './editing';
import { openTerrainPanel, refreshTerrainPanel } from './TerrainPanel';
import { parseVolume, parseDensity, tonnage, formatTonnes, measurementPayload } from './volumes';

const dms = (coordinate, positive, negative) => {
  const pad = n => n < 10 ? "0" + n : "" + n;
  const dd = Math.abs(coordinate),
        d = Math.floor(dd),
        m = Math.floor((dd - d) * 60),
        s = Math.round((dd - d - m / 60) * 3600 * 100) / 100;
  return `${pad(d)}° ${pad(m)}' ${pad(s)}" ${coordinate >= 0 ? positive : negative}`;
};

export default class MeasurePopup extends React.Component {
  static defaultProps = {
    map: {}, 
    model: {},
    resultFeature: {},
    projectId: null,
    saved: null
  };
  static propTypes = {
    map: PropTypes.object.isRequired,
    model: PropTypes.object.isRequired,
    resultFeature: PropTypes.object.isRequired,
    projectId: PropTypes.oneOfType([PropTypes.number, PropTypes.string]), // when no task is under the measurement
    saved: PropTypes.object // SavedMeasurements
  }

  constructor(props){
    super(props);

    let featureType = "Point";
    if (props.model.area !== 0) featureType = "Polygon";
    else if (props.model.length > 0) featureType = "LineString";

    this.state = {
        featureType,
        model: props.model,
        editing: false,
        volume: null, // to be calculated: {cut, fill, net, split}, false when there is no surface
        baseMethod: localStorage.getItem("measure_base_method") || "triangulate",
        density: localStorage.getItem("measure_density") || "",
        task: null,
        error: "",
        saving: false,
        savedMeasurement: null, // as stored in the project
        savedStale: false, // changed since it was saved
        saveError: ""
    };

    this.exportMeasurement = this.exportMeasurement.bind(this);
    this.getProperties = this.getProperties.bind(this);
    this.getGeoJSON = this.getGeoJSON.bind(this);

    this.editor = new PointEditor(props.map, props.resultFeature, this.handlePointsChanged, this.handleEditDone);
  }

  // Length, area and position after a point was moved or deleted
  handlePointsChanged = () => {
    const latlngs = this.editor.getLatLngs();
    const last = latlngs[latlngs.length - 1];
    const { length, area } = measure(latlngs, this.state.featureType === "Polygon");

    this.setState({
      model: Object.assign({}, this.state.model, {
        length,
        area,
        lastCoord: { dd: { x: last.lng, y: last.lat } }
      }),
      volume: null,
      error: "",
      savedStale: true
    });
  }

  handleEditPoints = e => {
    e.preventDefault();
    this.props.resultFeature.closePopup();
    this.setState({editing: true});
    this.editor.start();
  }

  handleEditDone = () => {
    const { resultFeature } = this.props;
    this.setState({editing: false});

    resultFeature.openPopup(resultFeature.getBounds ? resultFeature.getBounds().getCenter() : resultFeature.getLatLng());
    this.calculateVolume();
    refreshTerrainPanel(resultFeature);
  }

  openTerrain = e => {
    e.preventDefault();
    this.props.resultFeature.closePopup();
    openTerrainPanel({
      map: this.props.map,
      feature: this.props.resultFeature,
      task: this.state.task,
      projectId: this.projectId()
    });
  }

  componentDidMount(){
    this.calculateVolume();
    this.props.resultFeature._measurePopup = this;
    this.fitPopup();
  }

  componentDidUpdate(){
    this.fitPopup();
  }

  // The popup is measured before its content is ready: adjust its size,
  // then move the map if a part of it is outside
  fitPopup = () => {
    clearTimeout(this.fitTimeout);
    this.fitTimeout = setTimeout(() => {
      const popup = this.props.resultFeature.getPopup && this.props.resultFeature.getPopup();
      if (!popup || !popup.isOpen()) return;

      const { autoPan } = popup.options;
      popup.options.autoPan = true;
      popup.update();
      popup.options.autoPan = autoPan;
    }, 50);
  }

  componentWillUnmount(){
    clearTimeout(this.fitTimeout);
    this.editor.onDone = () => {};
    this.editor.stop();
    this.props.resultFeature._measurePopup = null;
  }

  getProperties(){
    const us = systems[this.lastUnitSystem];

    const result = {
      Length: us.length(this.state.model.length).value,
      Area: us.area(this.state.model.area).value
    };
    
    const { volume } = this.state;
    if (volume){
        // Volume was the only value before cut and fill were separated: kept for files read by other tools
        result.Volume = us.volume(Math.abs(volume.net)).value;
        if (volume.split){
            result.VolumeCut = us.volume(volume.cut).value;
            result.VolumeFill = us.volume(volume.fill).value;
            result.VolumeNet = us.volume(volume.net).value;

            const density = parseDensity(this.state.density);
            if (density !== null){
                result.Density = density; // t/m³
                result.Tonnage = tonnage(volume, density); // t
            }
        }
        result.BaseSurface = this.state.baseMethod;
    }

    result.UnitSystem = this.lastUnitSystem;
    
    return result;
  }

  getGeoJSON(){
    const geoJSON = this.props.resultFeature.toGeoJSON(14);
    geoJSON.properties = this.getProperties();
    return geoJSON;
  }

  exportMeasurement(){
    const geoJSON = {
      type: "FeatureCollection",
      features: [this.getGeoJSON()]
    };

    Utils.saveAs(JSON.stringify(geoJSON, null, 4), "measurement.geojson")
  }

  handleBaseMethodChange = (e) => {
    this.setState({baseMethod: e.target.value});
    localStorage.setItem("measure_base_method", e.target.value);
    setTimeout(() => {
      this.recalculateVolume();
    }, 0);
  }

  handleDensityChange = e => {
    this.setState({density: e.target.value, savedStale: true});
    localStorage.setItem("measure_density", e.target.value);
  }

  projectId(){
    const { task } = this.state;
    return (task && task.project) || this.props.projectId;
  }

  handleSave = e => {
    e.preventDefault();
    if (this.state.saving) return;

    const projectId = this.projectId();
    const { savedMeasurement, featureType, model, volume, baseMethod, task } = this.state;
    if (!projectId) return;

    const name = window.prompt(_("Name of this measurement:"), savedMeasurement ? savedMeasurement.name : "");
    if (name === null) return;
    if (name.trim() === ""){
      this.setState({saveError: _("A measurement needs a name to be saved.")});
      return;
    }

    const payload = measurementPayload({
      name: name.trim(),
      taskId: task ? task.id : null,
      geometry: this.props.resultFeature.toGeoJSON(14).geometry,
      featureType,
      length: model.length,
      area: model.area,
      volume,
      baseMethod,
      density: parseDensity(this.state.density)
    });

    this.setState({saving: true, saveError: ""});
    $.ajax({
        type: savedMeasurement ? 'PATCH' : 'POST',
        url: `/api/projects/${projectId}/measurements/` + (savedMeasurement ? `${savedMeasurement.id}/` : ''),
        data: JSON.stringify(payload),
        contentType: "application/json"
    }).done(measurement => {
        this.setState({saving: false, savedMeasurement: measurement, savedStale: false});
        if (this.props.saved){
          this.props.saved.add(measurement);
          this.props.map.fire("savedmeasurementschanged");
        }
    }).fail(xhr => {
        let saveError = _("Cannot save this measurement.");
        if (xhr && (xhr.status === 401 || xhr.status === 403 || xhr.status === 404)){
          saveError = _("Cannot save: you need permission to change this project.");
        }
        this.setState({saving: false, saveError});
    });
  }

  calculateVolume(){
    const { lastCoord } = this.state.model;
    const polygon = this.state.featureType == "Polygon";
    let layers = this.getLayersAtCoords(L.latLng(
            lastCoord.dd.y,
            lastCoord.dd.x
        ));

    // Did we select a layer?
    if (layers.length > 0){
        const layer = layers[layers.length - 1];
        const meta = layer[Symbol.for("meta")];
        if (meta){
            this.setState({task: meta.task});
            if (polygon) setTimeout(() => {
              this.recalculateVolume();
            }, 0);
        }else{
            console.warn("Cannot find [meta] symbol for layer: ", layer);
            this.setState({volume: false});
        }
    }else{
        this.setState({volume: false});
    }
  }

  recalculateVolume = () => {
    const { task, baseMethod } = this.state;
    if (!task) return;

    this.setState({volume: null, error: "", savedStale: true});

    $.ajax({
        type: 'POST',
        url: `/api/plugins/measure/task/${task.id}/volume`,
        data: JSON.stringify({
          area: this.props.resultFeature.toGeoJSON(14),
          method: baseMethod
        }),
        contentType: "application/json"
    }).done(result => {
        if (result.celery_task_id){
            Workers.waitForCompletion(result.celery_task_id, error => {
              if (error) this.setState({error});
              else{
                  Workers.getOutput(result.celery_task_id, (error, volume) => {
                      if (error) this.setState({error});
                      else{
                        const parsed = parseVolume(volume);
                        if (parsed) this.setState({volume: parsed});
                        else this.setState({error: interpolate(_("Invalid response: %(error)s"), { error: JSON.stringify(volume)})});
                      }
                  }, `/api/plugins/measure/task/${task.id}/volume/get/`);
              }
            });
        }else if (result.error){
            this.setState({error: result.error});
        }else{
            this.setState({error: interpolate(_("Invalid response: %(error)s"), { error: result})});
        }
    }).fail(error => {
        this.setState({error});
    });
  }

  // @return the layers in the map
    //      at a specific lat/lon
  getLayersAtCoords(latlng){
    const targetBounds = L.latLngBounds(latlng, latlng);

    const intersects = [];
    for (let l in this.props.map._layers){
        const layer = this.props.map._layers[l];

        if (layer.options && layer.options.bounds){
            if (targetBounds.intersects(layer.options.bounds)){
                intersects.push(layer);
            }
        }
    }

    return intersects;
  }

  render(){
    const { volume, error, featureType, model, saving, savedMeasurement, savedStale, saveError } = this.state;
    const density = parseDensity(this.state.density);
    const weight = tonnage(volume, density);
    const canSave = !!this.projectId() && !(featureType == "Polygon" && volume === null && !error);
    const us = unitSystem();
    this.lastUnitSystem = getUnitSystem();

    const baseMethods = [
      {label: _("Triangulate"), method: 'triangulate'},
      {label: _("Plane"), method: 'plane'},
      {label: _("Average"), method: 'average'},
      {label: _("Highest"), method: 'highest'},
      {label: _("Lowest"), method: 'lowest'}];

    return (<div className="plugin-measure popup">
        {featureType == "Point" && <p>{dms(model.lastCoord.dd.y, "N", "S")} <span className="coorddivider">/</span> {dms(model.lastCoord.dd.x, "E", "W")}</p>}
        {featureType == "Point" && <p>{model.lastCoord.dd.y.toFixed(6)} <span className="coorddivider">/</span> {model.lastCoord.dd.x.toFixed(6)}</p>}
        {featureType == "LineString" && <p className="value">{_("Length:")} <strong>{us.length(model.length).toString()}</strong></p>}
        {featureType == "Polygon" && <p className="value">{_("Perimeter:")} <strong>{us.length(model.length).toString()}</strong></p>}
        {featureType == "Polygon" && <p className="value">{_("Area:")} <strong>{us.area(model.area).toString()}</strong></p>}
        {featureType == "Polygon" && volume === null && !error && <p>{_("Volume:")} <i>{_("computing…")}</i> <i className="fa fa-cog fa-spin fa-fw" /></p>}
        {volume ? 
            [
              volume.split ? <p key="cut" className="value">{_("Above base (cut):")} <strong>{us.volume(volume.cut).toString()}</strong></p> : "",
              volume.split ? <p key="fill" className="value">{_("Below base (fill):")} <strong>{us.volume(volume.fill).toString()}</strong></p> : "",
              <p key="net" className="value">{volume.split ? _("Net volume:") : _("Volume:")} <strong>{us.volume(volume.split ? volume.net : Math.abs(volume.net)).toString()}</strong></p>,
              <p key="base" className="base-control">{_("Base surface:")} 
                <select className="form-control" value={this.state.baseMethod} onChange={this.handleBaseMethodChange}>
                  {baseMethods.map(bm => 
                      <option key={bm.method} 
                              value={bm.method}>{bm.label}</option>)}
                </select>
              </p>,
              volume.split ? <p key="density" className="base-control">{_("Density:")}
                <input type="number" min="0" step="0.05" className="form-control density" placeholder="t/m³"
                       title={_("Weight of one cubic meter of the material, in tonnes")}
                       value={this.state.density} onChange={this.handleDensityChange} />
                <span>t/m³</span>
              </p> : "",
              weight !== null ? <p key="weight" className="value">{_("Weight:")} <strong>{formatTonnes(weight)}</strong></p> : ""
            ]
        : ""}
        {error && <p>{_("Volume:")} <span className={"error theme-background-failed " + (error.length > 200 ? 'long' : '')}>{error}</span></p>}
        <a href="#" onClick={this.handleEditPoints} className="export-measurements edit-points"><i className="fa fa-draw-polygon"></i> {featureType == "Point" ? _("Move point") : _("Edit points")}</a>
        <a href="#" onClick={this.exportMeasurement} className="export-measurements"><i className="fa fa-download"></i> {_("Export to GeoJSON")}</a>
        {this.state.task && featureType == "Polygon" && <a href="#" onClick={this.openTerrain} className="export-measurements compare-design"><i className="fa fa-layer-group"></i> {_("Compare with design")}</a>}
        {this.state.task && featureType == "LineString" && <a href="#" onClick={this.openTerrain} className="export-measurements elevation-profile"><i className="fa fa-chart-area"></i> {_("Elevation profile")}</a>}
        {canSave && <a href="#" onClick={this.handleSave} className="export-measurements save-measurement">
            <i className={saving ? "fa fa-cog fa-spin" : "fa fa-save"}></i> {savedMeasurement ? (savedStale ? _("Save changes") : _("Rename")) : _("Save to project")}
          </a>}
        {savedMeasurement && !savedStale && <p className="saved-note"><i className="fa fa-check"></i> {interpolate(_("Saved as %(name)s"), { name: savedMeasurement.name })}</p>}
        {saveError && <p><span className="error theme-background-failed">{saveError}</span></p>}
    </div>);
  }
}