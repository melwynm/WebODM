import L from 'leaflet';
import { _ } from 'webodm/classes/gettext';

const HIT_DISTANCE = 12; // pixels around a point that count as the point
const DRAG_THRESHOLD = 4; // pixels the pointer moves before a click becomes a drag
const SELECTED_STYLE = {
  radius: 8,
  color: '#ffffff',
  weight: 3,
  opacity: 1,
  fillColor: '#f59e0b',
  fillOpacity: 1
};

const CLOSING_STYLE = {
  radius: 10,
  color: '#ffffff',
  weight: 3,
  opacity: 1,
  fillColor: '#22c55e',
  fillOpacity: 1
};

// The dot in the middle of a side: drag it to add a point there
const MIDDLE_STYLE = {
  radius: 5,
  color: '#ffffff',
  weight: 2,
  opacity: 1,
  fillColor: '#38bdf8',
  fillOpacity: 0.95,
  interactive: false
};
const MIDDLE_MIN_SIDE = 44; // pixels: shorter sides have no dot, it would cover their points
const DOUBLE_CLICK = 600; // milliseconds

// Middle of a side as seen on the map, or null when the side is too short
const middleOf = (map, a, b) => {
  const pa = map.latLngToContainerPoint(a),
        pb = map.latLngToContainerPoint(b);
  if (pa.distanceTo(pb) < MIDDLE_MIN_SIDE) return null;
  return map.containerPointToLatLng(pa.add(pb).divideBy(2));
};

const isTyping = e => {
  const tag = e.target && e.target.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
};

/**
 * Length in meters of a path and area in square meters of the ring it forms.
 * Same formulas as the measure control (haversine, spherical ring area)
 */
export function measure(latlngs, closed){
  const rad = Math.PI / 180;
  const path = closed && latlngs.length > 2 ? latlngs.concat([latlngs[0]]) : latlngs;

  let length = 0;
  for (let i = 1; i < path.length; i++){
    const a = path[i - 1], b = path[i];
    const dLat = (b.lat - a.lat) * rad,
          dLng = (b.lng - a.lng) * rad;
    const h = Math.pow(Math.sin(dLat / 2), 2) +
              Math.pow(Math.sin(dLng / 2), 2) * Math.cos(a.lat * rad) * Math.cos(b.lat * rad);
    length += 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h)) * 6371008.8;
  }

  let area = 0;
  if (latlngs.length > 2){
    const n = latlngs.length;
    for (let i = 0; i < n; i++){
      const lower = latlngs[i],
            middle = latlngs[(i + 1) % n],
            upper = latlngs[(i + 2) % n];
      area += (upper.lng - lower.lng) * rad * Math.sin(middle.lat * rad);
    }
    area = Math.abs(area * 6378137 * 6378137 / 2);
  }

  return { length, area };
}

/**
 * While a measurement is being drawn: click a point to select it, then drag it,
 * click the map to move it there, or delete it.
 * @param control {L.Control.Measure}
 * @param map {L.Map}
 */
export function editWhileDrawing(control, map){
  let selected = -1;
  let drag = null;
  let closing = false; // the pointer is on the first point: a click closes the shape
  let closingLine = null;
  let middles = null; // dots in the middle of the sides
  let lastAdded = null; // the point that the last click added, to tell a double click that finishes

  const help = L.DomUtil.create('p', 'point-help');
  const helpText = L.DomUtil.create('span', '', help);
  const deleteLink = L.DomUtil.create('button', 'delete-point', help);
  deleteLink.type = 'button';
  deleteLink.textContent = _("Delete point");
  control.$measuringPrompt.insertBefore(help, control.$measureTasks);

  const drawing = () => !!control._measureVertexes;

  const pointAt = e => {
    const latlngs = control._latlngs || [];
    const p = map.mouseEventToContainerPoint(e);
    let best = -1, bestDistance = HIT_DISTANCE;

    // The last points are drawn on top
    for (let i = latlngs.length - 1; i >= 0; i--){
      const d = map.latLngToContainerPoint(latlngs[i]).distanceTo(p);
      if (d <= bestDistance && (d < bestDistance || best === -1)){
        best = i;
        bestDistance = d;
      }
    }
    return best;
  };

  // Index of the side whose middle dot is at the pointer, or -1
  const middleAt = e => {
    const latlngs = control._latlngs || [];
    const p = map.mouseEventToContainerPoint(e);

    for (let i = 0; i < latlngs.length - 1; i++){
      const middle = middleOf(map, latlngs[i], latlngs[i + 1]);
      if (middle && map.latLngToContainerPoint(middle).distanceTo(p) <= HIT_DISTANCE) return i;
    }
    return -1;
  };

  const justAdded = i => !!lastAdded && i === lastAdded.index && Date.now() - lastAdded.time < DOUBLE_CLICK;

  const redraw = () => {
    if (!drawing()) return;

    const latlngs = control._latlngs;
    if (selected >= latlngs.length) selected = -1;

    control._addMeasureArea(latlngs);
    control._addMeasureBoundary(latlngs);

    control._measureVertexes.clearLayers();
    if (closing && !canClose()) closing = false;
    latlngs.forEach((latlng, i) => {
      const symbol = control._symbols.getSymbol(i === latlngs.length - 1 ? 'measureVertexActive' : 'measureVertex');
      const style = i === selected ? SELECTED_STYLE : (closing && i === 0 ? CLOSING_STYLE : null);
      const vertex = L.circleMarker(latlng, style ? Object.assign({}, symbol, style) : symbol)
                      .addTo(control._measureVertexes);
      if (closing && i === 0){
        vertex.bindTooltip(_("Click to close the shape"), {
          permanent: true,
          direction: 'top',
          offset: [0, -12],
          className: 'measure-close-tip'
        }).openTooltip();
      }
    });

    if (!middles) middles = L.layerGroup().addTo(control._layer);
    middles.clearLayers();
    for (let i = 0; i < latlngs.length - 1; i++){
      const middle = middleOf(map, latlngs[i], latlngs[i + 1]);
      if (middle) L.circleMarker(middle, MIDDLE_STYLE).addTo(middles);
    }
    control._measureVertexes.bringToFront();

    // Shows the side that closes the shape
    if (closingLine){
      control._layer.removeLayer(closingLine);
      closingLine = null;
    }
    if (closing){
      closingLine = L.polyline([latlngs[latlngs.length - 1], latlngs[0]], {
        color: CLOSING_STYLE.fillColor,
        weight: 3,
        dashArray: '6 6',
        interactive: false
      }).addTo(control._layer);
    }
    if (control._captureMarker && control._captureMarker._icon){
      control._captureMarker._icon.style.cursor = closing ? 'pointer' : '';
    }
    if (control._measureBoundary) control._measureBoundary.bringToFront();
    control._measureVertexes.bringToFront();

    if (latlngs.length > 0){
      control._updateResults();
      control._updateMeasureStartedWithPoints();
    }else{
      control._resultsModel = null;
      control._updateMeasureStartedNoPoints();
    }

    help.style.display = latlngs.length > 0 ? '' : 'none';
    helpText.textContent = selected !== -1 ?
      _("Point selected. Drag it, or click the map to move it there.") + " " :
      (_("Click a point to select it, double-click it to remove it. Drag a blue dot to add a point.") +
        (canClose() ? " " + _("Click the first point to close the shape.") : ""));
    deleteLink.style.display = selected !== -1 ? '' : 'none';
  };

  // With 3 points or more and nothing selected, the first point closes the shape
  const canClose = () => drawing() && control._latlngs.length >= 3 && selected === -1 && !drag;

  const onHover = e => {
    if (!drawing()) return;

    const now = canClose() && pointAt(e) === 0;
    if (now !== closing){
      closing = now;
      redraw();
    }
  };

  const select = i => {
    selected = i;
    redraw();
  };

  const deleteSelected = () => {
    if (!drawing() || selected === -1) return;
    control._latlngs.splice(selected, 1);
    selected = -1;
    redraw();
  };

  L.DomEvent.on(deleteLink, 'click', e => {
    L.DomEvent.stop(e);
    deleteSelected();
  });

  // Clicks: on a point select it, elsewhere move the selected point or add a new one
  const addPoint = control._handleMeasureClick;
  control._handleMeasureClick = function(e){
    const i = pointAt(e.originalEvent);
    const side = i === -1 ? middleAt(e.originalEvent) : -1;

    if (justAdded(i)){
      // Second click of the double click that finishes the measurement
    }else if (i === 0 && canClose()){
      control._handleMeasureDoubleClick();
    }else if (i !== -1){
      select(i === selected ? -1 : i);
    }else if (side !== -1){
      control._latlngs.splice(side + 1, 0, middleOf(map, control._latlngs[side], control._latlngs[side + 1]));
      select(side + 1);
    }else if (selected !== -1){
      control._latlngs[selected] = map.mouseEventToLatLng(e.originalEvent);
      redraw();
    }else{
      const count = control._latlngs.length;
      addPoint.call(this, e);
      if (control._latlngs.length > count) lastAdded = { index: count, time: Date.now() };
      redraw();
    }
  };

  // A double click on a point removes it. Elsewhere it finishes the measurement, as before
  const finish = control._handleMeasureDoubleClick;
  control._handleMeasureDoubleClick = function(e){
    if (e && e.originalEvent && drawing()){
      const i = pointAt(e.originalEvent);
      if (i !== -1 && !justAdded(i)){
        control._latlngs.splice(i, 1);
        selected = -1;
        redraw();
        return;
      }
    }
    return finish.apply(this, arguments);
  };

  // Dragging: all of the map is covered by the control's capture marker,
  // so the points themselves never receive events
  const onDragMove = e => {
    if (!drag || !drawing()) return;

    if (!drag.moved){
      if (Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) < DRAG_THRESHOLD) return;
      drag.moved = true;
      if (drag.index === -1){
        // The dot in the middle of a side becomes a new point
        drag.index = drag.side + 1;
        control._latlngs.splice(drag.index, 0, map.mouseEventToLatLng(e));
      }
      selected = drag.index;
    }
    control._latlngs[drag.index] = map.mouseEventToLatLng(e);
    redraw();
  };

  const onDragEnd = () => {
    document.removeEventListener('pointermove', onDragMove);
    document.removeEventListener('pointerup', onDragEnd);
    document.removeEventListener('pointercancel', onDragEnd);

    if (drag && drag.moved){
      // The browser sends a click after the drag, to the point or to whatever
      // both ends of the drag are in: it must not add a point or reach the map
      const swallow = e => {
        e.stopPropagation();
        e.preventDefault();
      };
      document.addEventListener('click', swallow, true);
      setTimeout(() => document.removeEventListener('click', swallow, true), 300);
    }
    drag = null;
  };

  const onPointerDown = e => {
    if (!drawing() || (e.button !== undefined && e.button > 0)) return;

    const i = pointAt(e);
    const side = i === -1 ? middleAt(e) : -1;
    if (i === -1 && side === -1) return;

    // Keep the map from being dragged instead of the point
    e.stopPropagation();
    if (e.type !== 'pointerdown') return;

    drag = { index: i, side, x: e.clientX, y: e.clientY, moved: false };
    document.addEventListener('pointermove', onDragMove);
    document.addEventListener('pointerup', onDragEnd);
    document.addEventListener('pointercancel', onDragEnd);
  };

  const listen = () => {
    const icon = control._captureMarker && control._captureMarker._icon;
    if (!icon || icon._editPoints) return;

    icon._editPoints = true;
    ['pointerdown', 'mousedown', 'touchstart'].forEach(type => icon.addEventListener(type, onPointerDown));
    // The capture marker does not pass its events on to the map
    icon.addEventListener('pointermove', onHover);
  };

  const setIcon = control._setCaptureMarkerIcon;
  control._setCaptureMarkerIcon = function(){
    const result = setIcon.apply(this, arguments);
    listen();
    return result;
  };

  const start = control._startMeasure;
  control._startMeasure = function(){
    selected = -1;
    const result = start.apply(this, arguments);
    listen();
    lastAdded = null;
    map.on('zoomend', redraw);
    help.style.display = 'none';
    return result;
  };

  const clear = control._clearMeasure;
  control._clearMeasure = function(){
    selected = -1;
    closing = false;
    onDragEnd();
    map.off('zoomend', redraw);
    if (middles){
      control._layer.removeLayer(middles);
      middles = null;
    }
    if (closingLine){
      control._layer.removeLayer(closingLine);
      closingLine = null;
    }
    return clear.apply(this, arguments);
  };

  document.addEventListener('keydown', e => {
    if (!drawing() || selected === -1 || isTyping(e)) return;

    if (e.key === 'Delete' || e.key === 'Backspace'){
      e.preventDefault();
      deleteSelected();
    }else if (e.key === 'Escape'){
      select(-1);
    }
  });

  help.style.display = 'none';
}

/**
 * Moves and deletes the points of a finished measurement
 */
export class PointEditor{
  // @param map {L.Map}
  // @param feature {L.Polygon|L.Polyline|L.CircleMarker} result of a measurement
  // @param onChange {Function} called when a point was moved or deleted
  // @param onDone {Function} called when editing ends
  constructor(map, feature, onChange, onDone){
    this.map = map;
    this.feature = feature;
    this.onChange = onChange;
    this.onDone = onDone;
    this.selected = -1;
    this.handles = null;
    this.bar = null;

    if (feature instanceof L.Polygon){
      this.type = "Polygon";
      this.minPoints = 3;
    }else if (feature instanceof L.Polyline){
      this.type = "LineString";
      this.minPoints = 2;
    }else{
      this.type = "Point";
      this.minPoints = 1;
    }
  }

  getLatLngs(){
    if (this.type === "Polygon") return this.feature.getLatLngs()[0].slice();
    if (this.type === "LineString") return this.feature.getLatLngs().slice();
    return [this.feature.getLatLng()];
  }

  setLatLngs(latlngs){
    if (this.type === "Point") this.feature.setLatLng(latlngs[0]);
    else this.feature.setLatLngs(latlngs);
  }

  active(){
    return !!this.handles;
  }

  start(){
    if (this.active()) return;

    this.handles = L.layerGroup().addTo(this.map);

    this.bar = L.DomUtil.create('div', 'measure-edit-bar', this.map.getContainer());
    L.DomEvent.disableClickPropagation(this.bar);
    L.DomEvent.disableScrollPropagation(this.bar);

    this.help = L.DomUtil.create('span', 'measure-edit-help', this.bar);
    this.deleteButton = L.DomUtil.create('button', 'btn btn-sm btn-danger measure-edit-delete', this.bar);
    this.deleteButton.type = 'button';
    this.deleteButton.textContent = _("Delete point");
    L.DomEvent.on(this.deleteButton, 'click', this.deleteSelected, this);

    const done = L.DomUtil.create('button', 'btn btn-sm btn-primary measure-edit-done', this.bar);
    done.type = 'button';
    done.textContent = _("Done");
    L.DomEvent.on(done, 'click', this.stop, this);

    document.addEventListener('keydown', this.handleKey);
    this.map.on('zoomend', this.draw, this);
    this.draw();
  }

  stop(){
    if (!this.active()) return;

    document.removeEventListener('keydown', this.handleKey);
    this.map.off('zoomend', this.draw, this);
    this.map.removeLayer(this.handles);
    L.DomUtil.remove(this.bar);
    this.handles = null;
    this.bar = null;
    this.selected = -1;

    this.onDone();
  }

  handleKey = e => {
    if (isTyping(e)) return;

    if ((e.key === 'Delete' || e.key === 'Backspace') && this.selected !== -1){
      e.preventDefault();
      this.deleteSelected();
    }else if (e.key === 'Escape'){
      this.stop();
    }
  }

  canDelete(){
    return this.selected !== -1 && this.getLatLngs().length > this.minPoints;
  }

  deleteSelected(){
    if (!this.canDelete()) return;

    const latlngs = this.getLatLngs();
    latlngs.splice(this.selected, 1);
    this.selected = -1;
    this.setLatLngs(latlngs);
    this.draw();
    this.onChange();
  }

  draw(){
    const latlngs = this.getLatLngs();

    this.handles.clearLayers();
    latlngs.forEach((latlng, i) => {
      const handle = L.marker(latlng, {
        draggable: true,
        keyboard: false,
        autoPanOnFocus: false,
        zIndexOffset: 2000,
        icon: L.divIcon({
          className: 'measure-edit-handle' + (i === this.selected ? ' selected' : ''),
          iconSize: [18, 18]
        })
      });

      handle.on('click', () => {
        // The handles are drawn again after each click, so a double click is two clicks on the same point
        const last = this.lastClick;
        this.lastClick = { index: i, time: Date.now() };

        if (last && last.index === i && Date.now() - last.time < DOUBLE_CLICK){
          this.lastClick = null;
          this.selected = i;
          if (this.canDelete()){
            this.deleteSelected();
            return;
          }
        }else{
          this.selected = i === this.selected ? -1 : i;
        }
        this.draw();
      });
      handle.on('dragstart', () => {
        this.selected = i;
        L.DomUtil.addClass(handle._icon, 'selected');
        this.updateBar();
      });
      handle.on('drag', () => {
        const moved = this.getLatLngs();
        moved[i] = handle.getLatLng();
        this.setLatLngs(moved);
      });
      handle.on('dragend', () => {
        this.draw();
        this.onChange();
      });

      handle.addTo(this.handles);
    });

    // Dots in the middle of the sides: drag one, or click it, to add a point there
    const sides = this.type === "Polygon" ? latlngs.length : latlngs.length - 1;
    for (let i = 0; this.type !== "Point" && i < sides; i++){
      const middle = middleOf(this.map, latlngs[i], latlngs[(i + 1) % latlngs.length]);
      if (!middle) continue;

      const dot = L.marker(middle, {
        draggable: true,
        keyboard: false,
        autoPanOnFocus: false,
        zIndexOffset: 1900,
        icon: L.divIcon({ className: 'measure-edit-handle middle', iconSize: [12, 12] })
      });
      const insert = () => {
        const added = this.getLatLngs();
        added.splice(i + 1, 0, dot.getLatLng());
        this.setLatLngs(added);
        this.selected = i + 1;
      };

      dot.on('click', () => {
        insert();
        this.draw();
        this.onChange();
      });
      dot.on('dragstart', insert);
      dot.on('drag', () => {
        const moved = this.getLatLngs();
        moved[i + 1] = dot.getLatLng();
        this.setLatLngs(moved);
      });
      dot.on('dragend', () => {
        this.draw();
        this.onChange();
      });

      dot.addTo(this.handles);
    }

    this.updateBar();
  }

  updateBar(){
    const count = this.getLatLngs().length;

    if (this.selected === -1){
      this.help.textContent = this.type === "Point" ?
        _("Drag the point to move it.") :
        _("Drag a point to move it, double-click it to remove it. Drag a blue dot to add a point.");
    }else if (count > this.minPoints){
      this.help.textContent = _("Point selected. Drag it to move it.");
    }else{
      this.help.textContent = this.type === "Polygon" ?
        _("An area needs 3 points: this point can only be moved.") :
        _("This point can only be moved.");
    }

    this.deleteButton.style.display = this.canDelete() ? '' : 'none';
  }
}
