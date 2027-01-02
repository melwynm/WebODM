import shp from 'shpjs';
import { _, interpolate } from './gettext';
import Utils from './Utils';

// CAD colors that can't be told apart from the photo, or that only mean "default"
const DEFAULT_DRAWING_COLOR = '#00e5ff';
const MAX_TEXT_LABELS = 300;

const drawingColor = feature => {
  const color = (feature.properties || {})._color;
  return !color || color === '#ffffff' || color === '#000000' ? DEFAULT_DRAWING_COLOR : color;
};

// @param opts.maxSize {Number} in bytes
// @param opts.drawing {Boolean} made from a CAD drawing: keep its colors and texts
// @param opts.renderer {L.Renderer} for drawings with many lines
export function addTempLayer(file, cb, opts = {}) {
  let maxSize = opts.maxSize || 5242880;

  //random color for each feature
  let getColor = () => {
    return 'rgb(' + (Math.floor(Math.random() * 256)) + ',' + (Math.floor(Math.random() * 256)) + ',' + (Math.floor(Math.random() * 256)) + ')';
  }

  if (file && file.size > maxSize) {
    let err = {};
    err.message = interpolate(_("%(file)s is bigger than %(size)s MB."), { file: file.name, size: Math.round(maxSize / 1048576) });
    cb(err);
  } else {
    //get just the first file
    //file = file[0];
    let reader = new FileReader();
    let isZipFile = file.name.slice(-3) === 'zip';
    if (isZipFile) {
      //zipped shapefile
      reader.onload = function () {
        if (reader.readyState != 2 || reader.error) {
          return;
        } else {
          shp(reader.result).then(function (geojson) {
            addLayer(geojson);
          }).catch(function (err) {
            err.message = interpolate(_("Not a proper zipped shapefile: %(file)s"), { file: file.name });
            cb(err);
          })
        }
      }
      reader.readAsArrayBuffer(file);
    } else {
      //geojson file
      reader.onload = function () {
        try {
          let geojson = JSON.parse(reader.result);
          addLayer(geojson);
        } catch (err) {
          err.message = interpolate(_("Not a proper JSON file: %(file)s"), { file: file.name });
          cb(err);
        }
      }
      reader.readAsText(file);
    }
  }

  let addLayer = (_geojson) => {
    const many = (_geojson.features || []).length > 1000;
    const pathOptions = opts.renderer && many ? { renderer: opts.renderer, pane: opts.renderer.options.pane } : {};
    const texts = opts.drawing ? _geojson.features.filter(f => f.properties && f.properties.Text).length : 0;

    let tempLayer =
      L.geoJson(_geojson, {
        ...pathOptions,
        style: function (feature) {
          if (opts.drawing) return {
            opacity: 1,
            weight: 2,
            fillOpacity: 0.08,
            color: drawingColor(feature)
          };
          return {
            opacity: 1,
            fillOpacity: 0.7,
            color: getColor()
          }
        },
        //for point layers
        pointToLayer: function (feature, latlng) {
          if (opts.drawing){
            const text = (feature.properties || {}).Text;
            if (text && texts <= MAX_TEXT_LABELS) return L.marker(latlng, {
              interactive: false,
              keyboard: false,
              icon: L.divIcon({
                className: 'design-overlay-text',
                iconSize: null,
                html: `<span style="color: ${drawingColor(feature)}">${Utils.escapeHtml(text)}</span>`
              })
            });
            return L.circleMarker(latlng, { ...pathOptions, radius: 3, weight: 2, color: drawingColor(feature), opacity: 1, fillOpacity: 0.7 });
          }
          return L.circleMarker(latlng, {
            radius: 6,
            color: getColor(),
            opacity: 1,
            fillOpacity: 0.7
          });
        },
        //
        onEachFeature: function (feature, layer) {
          if (feature.properties) {
            if (feature.properties) {
              layer.bindPopup(Object.keys(feature.properties).filter(k => k !== '_color').map(function (k) {
                return "<strong>" + Utils.escapeHtml(k) + ":</strong> " + Utils.escapeHtml(feature.properties[k]);
              }).join("<br />"), {
                  maxHeight: 200
                });
            }
          }
        }
      });
    tempLayer.options.bounds = tempLayer.getBounds();
    
    cb(null, tempLayer, file.name);
  }
}

export function addRemoteLayer(url, filename, cb, opts = {}) {
  fetch(url, { credentials: 'same-origin' })
    .then(response => {
      if (!response.ok) throw new Error(interpolate(_("Cannot load overlay: %(file)s"), { file: filename }));
      return response.blob();
    })
    .then(blob => {
      const file = new File([blob], filename || "design-overlay.geojson", { type: blob.type });
      addTempLayer(file, cb, opts);
    })
    .catch(cb);
}
