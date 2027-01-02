import L from 'leaflet';
import $ from 'jquery';
import { _ } from 'webodm/classes/gettext';
import { unitSystem } from 'webodm/classes/Units';
import { formatTonnes } from './volumes';

const STYLE = { color: "#f59e0b", weight: 3, fillColor: "#f59e0b", fillOpacity: 0.12 };

// Measurements kept with the project, drawn on the map
export default class SavedMeasurements{
  constructor(map, projectIds){
    this.map = map;
    this.projectIds = projectIds;
    this.group = L.featureGroup().addTo(map);
    this.layers = {};
    this.visible = true;
  }

  load(){
    this.projectIds.forEach(projectId => {
      $.getJSON(`/api/projects/${projectId}/measurements/`)
        .done(measurements => {
          if (!Array.isArray(measurements)) return;
          measurements.forEach(m => this.add(m));
          this.map.fire("savedmeasurementschanged");
        });
        // No access or no such project: there is nothing to show
    });
  }

  count(){
    return Object.keys(this.layers).length;
  }

  add(measurement){
    this.remove(measurement.id);
    if (!measurement.geometry) return;

    let layer;
    try{
      layer = L.geoJSON({ type: "Feature", geometry: measurement.geometry, properties: {} }, {
        style: () => STYLE,
        pointToLayer: (feature, latlng) => L.circleMarker(latlng, Object.assign({ radius: 6 }, STYLE, { fillOpacity: 0.9 }))
      });
    }catch(e){
      console.warn("Cannot draw measurement", measurement, e);
      return;
    }

    layer.bindTooltip(measurement.name, { sticky: true });
    layer.bindPopup(() => this.popupContent(measurement), { minWidth: 220, maxWidth: 300, className: "leaflet-measure-resultpopup" });
    layer._savedMeasurement = measurement;
    this.layers[measurement.id] = layer;
    this.group.addLayer(layer);
  }

  remove(id){
    const layer = this.layers[id];
    if (layer){
      this.group.removeLayer(layer);
      delete this.layers[id];
    }
  }

  toggle(){
    this.visible = !this.visible;
    if (this.visible) this.group.addTo(this.map);
    else this.map.removeLayer(this.group);
    return this.visible;
  }

  // @param exclude ids to leave out, as keys of an object
  toGeoJSON(exclude = {}){
    return Object.keys(this.layers).filter(id => !exclude[id]).map(id => {
      const m = this.layers[id]._savedMeasurement;
      return {
        type: "Feature",
        geometry: m.geometry,
        properties: {
          Name: m.name,
          Length: m.length_m,
          Area: m.area_m2,
          VolumeCut: m.cut_m3,
          VolumeFill: m.fill_m3,
          VolumeNet: m.net_m3,
          BaseSurface: m.base_method,
          Density: m.density_t_m3,
          Tonnage: m.tonnage_t,
          UnitSystem: "metric",
          Saved: true
        }
      };
    });
  }

  // Built with DOM nodes and textContent: names are typed by users
  popupContent(m){
    const us = unitSystem();
    const root = document.createElement("div");
    root.className = "plugin-measure popup saved";

    const line = (label, value, cls = "value") => {
      const p = document.createElement("p");
      p.className = cls;
      if (label) p.appendChild(document.createTextNode(label + " "));
      const strong = document.createElement("strong");
      strong.textContent = value;
      p.appendChild(strong);
      root.appendChild(p);
    };
    const has = v => v !== null && v !== undefined;

    line("", m.name, "value name");
    if (m.measurement_type === "line" && has(m.length_m)) line(_("Length:"), us.length(m.length_m).toString());
    if (m.measurement_type === "polygon"){
      if (has(m.length_m)) line(_("Perimeter:"), us.length(m.length_m).toString());
      if (has(m.area_m2)) line(_("Area:"), us.area(m.area_m2).toString());
      if (has(m.cut_m3)) line(_("Above base (cut):"), us.volume(m.cut_m3).toString());
      if (has(m.fill_m3)) line(_("Below base (fill):"), us.volume(m.fill_m3).toString());
      if (has(m.net_m3)) line(_("Net volume:"), us.volume(m.net_m3).toString());
      if (has(m.tonnage_t)) line(_("Weight:"), formatTonnes(m.tonnage_t));
    }

    const note = document.createElement("p");
    const date = m.created_at ? new Date(m.created_at).toLocaleDateString() : "";
    note.textContent = [m.task_name, m.created_by, date].filter(v => !!v).join(" · ");
    root.appendChild(note);

    const del = document.createElement("a");
    del.href = "#";
    del.className = "export-measurements";
    del.innerHTML = '<i class="fa fa-trash"></i> ';
    del.appendChild(document.createTextNode(_("Delete")));
    del.addEventListener("click", e => {
      e.preventDefault();
      if (!window.confirm(_("Delete this saved measurement?"))) return;

      $.ajax({ type: "DELETE", url: `/api/projects/${m.project}/measurements/${m.id}/` })
        .done(() => {
          this.remove(m.id);
          this.map.fire("savedmeasurementschanged");
        })
        .fail(() => {
          const error = document.createElement("p");
          error.className = "error";
          error.textContent = _("Cannot delete this measurement. You may not have permission to change this project.");
          root.appendChild(error);
        });
    });
    root.appendChild(del);

    return root;
  }
}
