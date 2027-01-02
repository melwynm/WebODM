import React from 'react';
import ReactDOM from 'ReactDOM';
import '../css/Map.scss';
import 'leaflet/dist/leaflet.css';
import Leaflet from 'leaflet';
import async from 'async';
import '../vendor/leaflet/Leaflet.Autolayers/css/leaflet.auto-layers.css';
import '../vendor/leaflet/Leaflet.Autolayers/leaflet-autolayers';
// import '../vendor/leaflet/L.TileLayer.NoGap';
import Dropzone from '../vendor/dropzone';
import $ from 'jquery';
import ErrorMessage from './ErrorMessage';
import ImagePopup from './ImagePopup';
import GCPPopup from './GCPPopup';
import SwitchModeButton from './SwitchModeButton';
import ShareButton from './ShareButton';
import AssetDownloads from '../classes/AssetDownloads';
import {addTempLayer, addRemoteLayer} from '../classes/TempLayer';
import PropTypes from 'prop-types';
import PluginsAPI from '../classes/plugins/API';
import Basemaps from '../classes/Basemaps';
import Standby from './Standby';
import LayersControl from './LayersControl';
import AssetDownloadButtons from './AssetDownloadButtons';
import CropButton from './CropButton';
import update from 'immutability-helper';
import Utils from '../classes/Utils';
import '../vendor/leaflet/Leaflet.Ajax';
import 'rbush';
import '../vendor/leaflet/leaflet-markers-canvas';
import '../vendor/leaflet/Leaflet.SideBySide/leaflet-side-by-side';
import { _, interpolate } from '../classes/gettext';
import UnitSelector from './UnitSelector';
import MonitoringCompareButton from './MonitoringCompareButton';
import { unitSystem, toMetric } from '../classes/Units';
import markerIcon from 'leaflet/dist/images/marker-icon.png';
import markerIcon2x from 'leaflet/dist/images/marker-icon-2x.png';
import markerShadow from 'leaflet/dist/images/marker-shadow.png';

// Leaflet can't find its own images in a bundle
delete Leaflet.Icon.Default.prototype._getIconUrl;
Leaflet.Icon.Default.mergeOptions({
  iconUrl: markerIcon,
  iconRetinaUrl: markerIcon2x,
  shadowUrl: markerShadow
});

const IOU_THRESHOLD = 0.7;

class Map extends React.Component {
  static defaultProps = {
    showBackground: false,
    mapType: "orthophoto",
    public: false,
    publicEdit: false,
    shareButtons: true,
    permissions: ["view"],
    thermal: false
  };

  static propTypes = {
    showBackground: PropTypes.bool,
    tiles: PropTypes.array.isRequired,
    mapType: PropTypes.oneOf(['orthophoto', 'plant', 'dsm', 'dtm']),
    public: PropTypes.bool,
    publicEdit: PropTypes.bool,
    shareButtons: PropTypes.bool,
    permissions: PropTypes.array,
    thermal: PropTypes.bool,
    project: PropTypes.object
  };

  constructor(props) {
    super(props);
    
    this.state = {
      error: "",
      singleTask: null, // When this is set to a task, show a switch mode button to view the 3d model
      pluginActionButtons: [],
      showLoading: false, // for drag&drop of files and first load
      opacity: 100,
      imageryLayers: [],
      overlays: [],
      annotations: [],
      rightLayers: [],
      monitoringComparison: null
    };

    this.basemaps = {};
    this.mapBounds = null;
    this.autolayers = null;
    this.taskCount = 1;
    this.addedCameraShots = {};
    this.zIndexGroupMap = {};
    this.ious = {};

    this.loadImageryLayers = this.loadImageryLayers.bind(this);
    this.updatePopupFor = this.updatePopupFor.bind(this);
    this.handleMapMouseDown = this.handleMapMouseDown.bind(this);
  }

  getProjectId = () => {
    const project = this.props.project || {};
    const tile = this.props.tiles[0];
    return project.id || (tile && tile.meta && tile.meta.task && tile.meta.task.project);
  }

  fetchDesignOverlay = (overlay, cb) => {
    if (overlay.extension !== 'dxf'){
      addRemoteLayer(overlay.file_url, overlay.source_filename || overlay.name, cb);
      return;
    }

    // The server makes a GeoJSON from the drawing. Drawings with many lines are
    // drawn on a canvas, under the measurements so that these can still be clicked
    if (!this.designRenderer){
      this.map.createPane('designOverlays').style.zIndex = 390;
      this.designRenderer = Leaflet.canvas({pane: 'designOverlays', tolerance: 4});
    }
    addRemoteLayer(overlay.map_url, `${overlay.name}.geojson`, cb, {
      drawing: true,
      maxSize: 100 * 1048576,
      renderer: this.designRenderer
    });
  }

  addDesignOverlayLayer = (overlay) => {
    if (!overlay || !overlay.is_map_overlay || !overlay.file_url) return;

    this.fetchDesignOverlay(overlay, (err, layer) => {
      if (err){
        this.setState({ error: err.message || JSON.stringify(err) });
        return;
      }

      layer.addTo(this.map);
      layer[Symbol.for("meta")] = {
        name: overlay.name,
        designOverlay: true,
        source: overlay
      };
      this.setState(update(this.state, {
        overlays: {$push: [layer]}
      }));
    });
  }

  loadDesignOverlays = () => {
    const projectId = this.getProjectId();
    if (!projectId) return;

    $.getJSON(`/api/projects/${projectId}/design-overlays/`)
      .done(overlays => overlays.forEach(this.addDesignOverlayLayer))
      .fail(xhr => {
        if (xhr.status !== 404) this.setState({ error: xhr.responseText || _("Cannot load design overlays") });
      });
  }

  uploadDesignOverlay = (file, done) => {
    const projectId = this.getProjectId();
    if (!projectId){
      done(new Error(_("Cannot save overlay without a project.")));
      return;
    }

    const formData = new FormData();
    formData.append('file', file);
    formData.append('name', file.name.replace(/\.[^/.]+$/, ''));

    $.ajax({
      url: `/api/projects/${projectId}/design-overlays/`,
      method: 'POST',
      data: formData,
      processData: false,
      contentType: false
    }).done(overlay => done(null, overlay))
      .fail(xhr => done(new Error(Utils.responseError(xhr, _("Cannot save design overlay.")))));
  }

  fieldPhotoTitle = (photo) => {
    return photo.name || photo.source_filename || _("Field Photo");
  }

  buildFieldPhotoPopup = (photo, group, marker) => {
    const container = document.createElement('div');
    container.className = 'field-photo-popup';

    const title = document.createElement('strong');
    title.textContent = this.fieldPhotoTitle(photo);
    container.appendChild(title);

    if (photo.image_url){
      const link = document.createElement('a');
      link.href = photo.image_url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';

      const image = document.createElement('img');
      image.src = photo.image_url;
      image.alt = this.fieldPhotoTitle(photo);
      image.style.display = 'block';
      image.style.maxWidth = '220px';
      image.style.maxHeight = '180px';
      image.style.marginTop = '8px';
      image.style.objectFit = 'cover';
      link.appendChild(image);
      container.appendChild(link);
    }

    if (photo.description){
      const description = document.createElement('div');
      description.textContent = photo.description;
      description.style.marginTop = '8px';
      container.appendChild(description);
    }

    const meta = document.createElement('div');
    meta.className = 'field-photo-popup-meta';
    meta.style.marginTop = '6px';
    meta.style.fontSize = '12px';
    meta.textContent = photo.is_360 ? _("360 photo") : _("Ground photo");
    container.appendChild(meta);

    if (this.props.permissions.indexOf("change") !== -1 || this.props.publicEdit){
      const deleteLink = document.createElement('a');
      deleteLink.href = 'javascript:void(0);';
      deleteLink.textContent = _("Delete");
      deleteLink.style.display = 'inline-block';
      deleteLink.style.marginTop = '8px';
      deleteLink.onclick = () => {
        if (!window.confirm(_("Are you sure you want to delete this?"))) return;
        this.deleteFieldPhoto(photo, group, marker);
      };
      container.appendChild(deleteLink);
    }

    return container;
  }

  createFieldPhotoMarker = (photo, group) => {
    if (!photo || !photo.location || !photo.location.coordinates) return null;

    const latlng = [photo.location.coordinates[1], photo.location.coordinates[0]];
    const marker = L.marker(latlng, {
      icon: L.divIcon({
        className: 'field-photo-marker',
        html: '<i class="fa fa-camera"></i>',
        iconSize: [28, 28],
        iconAnchor: [14, 14]
      })
    });
    marker.bindPopup(this.buildFieldPhotoPopup(photo, group, marker));
    marker[Symbol.for("meta")] = {
      name: this.fieldPhotoTitle(photo),
      fieldPhoto: true,
      source: photo
    };
    return marker;
  }

  addFieldPhotoLayer = (photos) => {
    if (!photos || !photos.length) return;

    const group = L.featureGroup();
    photos.forEach(photo => {
      const marker = this.createFieldPhotoMarker(photo, group);
      if (marker) group.addLayer(marker);
    });

    if (!group.getLayers().length) return;

    group.addTo(this.map);
    group[Symbol.for("meta")] = {
      name: _("Field Photos"),
      icon: "fa fa-camera fa-fw",
      fieldPhotos: true
    };
    this.setState(update(this.state, {
      overlays: {$push: [group]}
    }));
  }

  loadFieldPhotos = () => {
    const projectId = this.getProjectId();
    if (!projectId) return;

    $.getJSON(`/api/projects/${projectId}/field-photos/`)
      .done(photos => this.addFieldPhotoLayer(photos))
      .fail(xhr => {
        if (xhr.status !== 404) this.setState({ error: xhr.responseText || _("Cannot load field photos") });
      });
  }

  fieldPhotoGroup = () => {
    return this.state.overlays.find(layer => ((layer && layer[Symbol.for("meta")]) || {}).fieldPhotos);
  }

  uploadFieldPhoto = (latlng, file) => {
    const projectId = this.getProjectId();
    if (!projectId || !latlng || !file) return;

    const formData = new FormData();
    formData.append('image', file);
    formData.append('name', file.name.replace(/\.[^/.]+$/, ''));
    formData.append('location', JSON.stringify({
      type: 'Point',
      coordinates: [latlng.lng, latlng.lat]
    }));
    if (this.state.singleTask && this.state.singleTask.id){
      formData.append('task', this.state.singleTask.id);
    }

    this.setState({showLoading: true});
    $.ajax({
      url: `/api/projects/${projectId}/field-photos/`,
      method: 'POST',
      data: formData,
      processData: false,
      contentType: false
    }).done(photo => {
      let group = this.fieldPhotoGroup();
      let needsAdd = false;
      if (!group){
        group = L.featureGroup();
        group[Symbol.for("meta")] = {
          name: _("Field Photos"),
          icon: "fa fa-camera fa-fw",
          fieldPhotos: true
        };
        needsAdd = true;
      }

      const marker = this.createFieldPhotoMarker(photo, group);
      if (marker) group.addLayer(marker);
      if (needsAdd){
        group.addTo(this.map);
        this.setState(update(this.state, {
          overlays: {$push: [group]},
          showLoading: {$set: false}
        }));
      }else{
        this.setState({showLoading: false});
        this.updateLayersControl();
      }
    }).fail(xhr => {
      this.setState({ error: xhr.responseText || _("Cannot save field photo."), showLoading: false });
    });
  }

  deleteFieldPhoto = (photo, group, marker) => {
    const projectId = this.getProjectId();
    if (!projectId || !photo || !photo.id) return;

    $.ajax({
      url: `/api/projects/${projectId}/field-photos/${photo.id}/`,
      method: 'DELETE'
    }).done(() => {
      if (group && marker) group.removeLayer(marker);
      if (group && !group.getLayers().length){
        group.remove();
        this.setState({
          overlays: this.state.overlays.filter(layer => layer !== group)
        });
      }else{
        this.updateLayersControl();
      }
    }).fail(xhr => {
      this.setState({ error: xhr.responseText || _("Cannot delete field photo.") });
    });
  }

  chooseFieldPhotoFile = (latlng) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.onchange = () => {
      const file = input.files && input.files[0];
      if (file) this.uploadFieldPhoto(latlng, file);
    };
    input.click();
  }

  startFieldPhotoCapture = () => {
    if (!this.map) return;

    this.setState({ error: _("Click the map location for the field photo.") });
    L.DomUtil.addClass(this.container, 'field-photo-capture-active');
    this.map.once('click', e => {
      L.DomUtil.removeClass(this.container, 'field-photo-capture-active');
      this.setState({ error: "" });
      this.chooseFieldPhotoFile(e.latlng);
    });
  }


  isMonitoringLayer = (layer) => {
    return !!((layer && layer[Symbol.for("meta")]) || {}).monitoring;
  }

  decorateMonitoringLayer = (layer, meta) => {
    layer[Symbol.for("meta")] = meta;

    layer.getLatLng = () => {
      return this.lastClickedLatLng ? this.lastClickedLatLng : layer.options.bounds.getCenter();
    };

    layer.show = function(){
      if (!this._map) this.addTo(meta.mapRef);
      else if (this.getContainer()) this.getContainer().style.display = '';
    };
    layer.hide = function(){
      if (this.getContainer()) this.getContainer().style.display = 'none';
    };
    layer.isHidden = function(){
      if (!this.getContainer()) return false;
      return this.getContainer().style.display === 'none';
    };
    layer.setZIndex = function(z){
      if (this._originalZ === undefined) this._originalZ = this.options.zIndex;
      this.options.zIndex = z;
      this._updateZIndex();
    };
    layer.restoreZIndex = function(){
      if (this._originalZ !== undefined){
        this.setZIndex(this._originalZ);
      }
    };
    layer.bringToFront = function(){
      this.setZIndex(this.options.zIndex + 10000);
    };

    return layer;
  }

  clearMonitoringComparison = () => {
    const isMonitoring = this.isMonitoringLayer;
    const imageryLayers = this.state.imageryLayers.filter(layer => !isMonitoring(layer));
    const overlays = this.state.overlays.filter(layer => !isMonitoring(layer));
    const rightLayers = this.state.rightLayers.filter(layer => !isMonitoring(layer));

    this.state.imageryLayers.filter(isMonitoring).forEach(layer => layer.remove());
    this.state.overlays.filter(isMonitoring).forEach(layer => layer.remove());

    if (this.sideBySideCtrl){
      if (rightLayers.length === 0){
        this.removeSideBySideCtrl();
      }else{
        this.sideBySideCtrl.setRightLayers(rightLayers);
      }
    }

    this.setState({
      imageryLayers,
      overlays,
      rightLayers,
      monitoringComparison: null
    });
  }

  buildMonitoringLayer = (layerConfig, comparison, asOverlay = false) => {
    const referenceTask = comparison.reference_task || this.state.singleTask;
    const compareTask = comparison.compare_task || {};
    const bounds = Leaflet.latLngBounds([
      layerConfig.bounds.slice(0, 2).reverse(),
      layerConfig.bounds.slice(2, 4).reverse()
    ]);

    const query = {
      size: 512,
      cache: Math.floor(Math.random() * 1000000)
    };
    if (Array.isArray(layerConfig.rescale) && layerConfig.rescale.length === 2){
      query.rescale = `${layerConfig.rescale[0]},${layerConfig.rescale[1]}`;
    }

    const url = Utils.buildUrlWithQuery(layerConfig.url, query);
    const baseZIndex = this.typeZIndex('orthophoto', this.zIndexGroupMap[(referenceTask || {}).id] || 1);
    const layer = Leaflet.tileLayer(url, {
      bounds,
      minZoom: 0,
      maxZoom: (layerConfig.maxzoom || 24) + 99,
      maxNativeZoom: Math.max(0, (layerConfig.maxzoom || 24) - 1),
      tileSize: 512,
      opacity: layerConfig.opacity !== undefined ? layerConfig.opacity : (asOverlay ? 0.8 : this.state.opacity / 100),
      detectRetina: true,
      zIndex: asOverlay ? baseZIndex + 2 : baseZIndex + 1,
    });

    const meta = {
      name: layerConfig.name,
      icon: layerConfig.icon,
      raster: !asOverlay,
      monitoring: true,
      sideBySide: !!layerConfig.side_by_side,
      type: 'orthophoto',
      task: referenceTask,
      autoExpand: false,
      monitoringInfo: {
        referenceTaskName: referenceTask ? referenceTask.name : '',
        compareTaskName: compareTask.name || '',
        referenceCreatedAt: referenceTask ? referenceTask.created_at : null,
        compareCreatedAt: compareTask.created_at || null,
        shiftMeters: comparison.alignment.shift_meters,
        confidence: comparison.alignment.confidence,
        warnings: comparison.alignment.warnings || [],
        stats: layerConfig.stats || null
      },
      mapRef: this.map
    };

    if (this.taskCount > 1 && referenceTask){
      meta.group = {id: referenceTask.id, name: referenceTask.name};
    }

    return this.decorateMonitoringLayer(layer, meta);
  }

  applyMonitoringComparison = (comparison) => {
    const imageryLayers = this.state.imageryLayers.filter(layer => !this.isMonitoringLayer(layer));
    const overlays = this.state.overlays.filter(layer => !this.isMonitoringLayer(layer));
    const rightLayers = this.state.rightLayers.filter(layer => !this.isMonitoringLayer(layer));

    this.state.imageryLayers.filter(layer => this.isMonitoringLayer(layer)).forEach(layer => layer.remove());
    this.state.overlays.filter(layer => this.isMonitoringLayer(layer)).forEach(layer => layer.remove());
    if (this.sideBySideCtrl){
      if (rightLayers.length === 0){
        this.removeSideBySideCtrl();
      }else{
        this.sideBySideCtrl.setRightLayers(rightLayers);
      }
    }

    const monitoringLayerConfigs = Object.keys(comparison.layers || {}).map(key => comparison.layers[key]);
    const builtLayers = monitoringLayerConfigs.map(layerConfig =>
      this.buildMonitoringLayer(layerConfig, comparison, !layerConfig.side_by_side)
    );

    if (this.props.mapType === 'orthophoto'){
      builtLayers.forEach(layer => layer.addTo(this.map));
    }

    this.setState({
      imageryLayers: imageryLayers.concat(builtLayers.filter(layer => layer[Symbol.for("meta")].raster)),
      overlays: overlays.concat(builtLayers.filter(layer => !layer[Symbol.for("meta")].raster)),
      rightLayers,
      monitoringComparison: comparison
    }, () => {
      const firstLayer = builtLayers[0];
      if (firstLayer && firstLayer.options && firstLayer.options.bounds){
        this.map.fitBounds(firstLayer.options.bounds);
      }
    });
  }
  countTasks = () => {
    let tasks = {};
    this.props.tiles.forEach(tile => {
        tasks[tile.meta.task.id] = true;
    });
    return Object.keys(tasks).length;
  }

  updateOpacity = (evt) => {
    this.setState({
      opacity: parseFloat(evt.target.value),
    });
  }

  updatePopupFor(layer){
    const popup = layer.getPopup ? layer.getPopup() : null;
    if (!popup || !popup.getContent) return;
    $('#layerOpacity', popup.getContent()).val(layer.options.opacity);
  }

  tdPopupButtonUrl = (task) => {
    if (this.props.public){
      return `/public/task/${task.id}/3d/`;
    }else{
      return `/3d/project/${task.project}/task/${task.id}/`;
    }
  }

  typeToHuman = (type, thermal = false) => {
      switch(type){
          case "orthophoto":
              return _("Orthophoto");
          case "plant":
              return thermal ? _("Thermal") : _("Plant Health");
          case "dsm":
              return _("Surface Model");
          case "dtm":
              return _("Terrain Model");
      }
      return "";
  }

  typeToIcon = (type, thermal = false) => {
    switch(type){
        case "orthophoto":
            return "fa fa-picture-o fa-fw";
        case "plant":
            return thermal ? "fa fa-fire fa-fw" : "fa fa-leaf fa-fw";
        case "dsm":
            return "fa fa-area-chart fa-fw";
        case "dtm":
            return "fa fa-line-chart fa-fw";
    }
    return "";
  }

  typeZIndex = (type, zIndexGroup = 1) => {
    return ["dsm", "dtm", "orthophoto", "plant"].indexOf(type) + 1 + zIndexGroup * 10;
  }

  hasBands = (bands, orthophoto_bands) => {
    if (!orthophoto_bands) return false;

    for (let i = 0; i < bands.length; i++){
      if (orthophoto_bands.find(b => b.description !== null && b.description.toLowerCase() === bands[i].toLowerCase()) === undefined) return false;
    }
    
    return true;
  }

  computeIOU = (b1, b2) => {
    const [x1Min, y1Min, x1Max, y1Max] = b1;
    const [x2Min, y2Min, x2Max, y2Max] = b2;
  
    const interXMin = Math.max(x1Min, x2Min);
    const interYMin = Math.max(y1Min, y2Min);
    const interXMax = Math.min(x1Max, x2Max);
    const interYMax = Math.min(y1Max, y2Max);
  
    const interWidth = Math.max(0, interXMax - interXMin);
    const interHeight = Math.max(0, interYMax - interYMin);
    const interArea = interWidth * interHeight;
  
    const area1 = (x1Max - x1Min) * (y1Max - y1Min);
    const area2 = (x2Max - x2Min) * (y2Max - y2Min);
    const unionArea = area1 + area2 - interArea;
  
    if (unionArea === 0) return 0;
  
    return interArea / unionArea;
  }

  loadImageryLayers(forceAddLayers = false){
    // Cancel previous requests
    if (this.tileJsonRequests) {
        this.tileJsonRequests.forEach(tileJsonRequest => tileJsonRequest.abort());
        this.tileJsonRequests = [];
    }

    this.taskCount = this.countTasks();

    const { tiles } = this.props,
          layerId = layer => {
            const meta = layer[Symbol.for("meta")];
            return meta.task.project + "_" + meta.task.id;
          };

    // Remove all previous imagery layers
    // and keep track of which ones were selected
    const prevSelectedLayers = [];

    this.state.imageryLayers.forEach(layer => {
      if (!this.isMonitoringLayer(layer) && this.map.hasLayer(layer)) prevSelectedLayers.push(layerId(layer));
      layer.remove();
    });
    this.state.overlays.filter(layer => this.isMonitoringLayer(layer)).forEach(layer => layer.remove());
    this.setState({
      singleTask: null,
      imageryLayers: [],
      rightLayers: [],
      overlays: this.state.overlays.filter(layer => !this.isMonitoringLayer(layer)),
      monitoringComparison: null
    });

    // Request new tiles
    return new Promise((resolve, reject) => {
      this.tileJsonRequests = [];

      // Set a zIndexGroup
      this.zIndexGroupMap = {};
      let zIdx = 1;
      for (let i = tiles.length - 1; i >= 0; i--){
        if (!tiles[i].zIndexGroup){
          const taskId = tiles[i].meta.task.id;
          if (!this.zIndexGroupMap[taskId]) this.zIndexGroupMap[taskId] = zIdx++;
          tiles[i].zIndexGroup = this.zIndexGroupMap[taskId];
        }
      }

      // Compute IoU scores
      // This gives us an idea of overlap between tasks
      // so that we can decide to show them in project map view
      this.ious = {};
      for (let i = tiles.length - 1; i >= 0; i--){
        const taskId = tiles[i].meta.task.id;
        if (this.ious[taskId] === undefined){
          for (let j = i - 1; j >= 0; j--){
            const tId = tiles[j].meta.task.id;
            if (tId === taskId) continue;
            if (!tiles[i].meta.task.extent || !tiles[j].meta.task.extent) continue;
            
            const iou = this.computeIOU(tiles[i].meta.task.extent, tiles[j].meta.task.extent);
            if (this.ious[taskId] === undefined){
              this.ious[taskId] = iou;
            }else{
              this.ious[taskId] = Math.max(this.ious[taskId], iou);
            }
          }
        }
      }
      this.ious[tiles[0].meta.task.id] = 0; // First task is always visible

      async.each(tiles, (tile, done) => {
        const { url, type, zIndexGroup } = tile;
        const meta = Utils.clone(tile.meta);

        let metaUrl = url + "metadata";
        let unitForward = value => value;
        let unitBackward = value => value;
        let queryParams = {};

        if (type == "plant"){
          if (meta.task && meta.task.has_thermal){
            queryParams = {
              formula: 'Celsius',
              bands: 'L',
              color_map: 'magma'
            };
          }else if (meta.task && meta.task.orthophoto_bands && meta.task.orthophoto_bands.length === 2){
            // Single band, probably thermal dataset, in any case we can't render NDVI
            // because it requires 3 bands
            queryParams = {
              formula: 'Celsius',
              bands: 'L',
              color_map: 'magma'
            };
          }else if (meta.task && meta.task.orthophoto_bands){
            let formula = this.hasBands(["red", "green", "nir"], meta.task.orthophoto_bands) ? "NDVI" : "VARI";
            queryParams = {
              formula,
              bands: 'auto',
              color_map: 'rdylgn'
            };
          }else{
            // This should never happen?
            queryParams = {
              formula: 'NDVI',
              bands: 'RGN',
              color_map: 'rdylgn'
            };
          }
        }else if (type == "dsm" || type == "dtm"){
          queryParams = {
            hillshade: 6,
            color_map: 'viridis'
          };
          unitForward = value => {
            return unitSystem().elevation(value).value;
          };
          unitBackward = value => {
            let unitValue = unitSystem().elevation(0);
            unitValue.value = value;
            return toMetric(unitValue).value;
          };
        }

        if (meta.task.crop) queryParams.crop = 1;

        metaUrl += Utils.toSearchQuery(queryParams);

        this.tileJsonRequests.push($.getJSON(metaUrl)
          .done(mres => {
            const { scheme, name, maxzoom, statistics } = mres;

            const bounds = Leaflet.latLngBounds(
                [mres.bounds.value.slice(0, 2).reverse(), mres.bounds.value.slice(2, 4).reverse()]
              );

            // Build URL
            let tileUrl = mres.tiles[0];
            const TILESIZE = 512;
            
            // Set rescale
            if (statistics){
                const params = Utils.queryParams({search: tileUrl.slice(tileUrl.indexOf("?"))});
                if (statistics["1"]){
                    // Add rescale
                    let min = Infinity;
                    let max = -Infinity;
                    if (type === 'plant'){
                      // percentile
                      for (let b in statistics){
                        min = Math.min(statistics[b]["percentiles"][0]);
                        max = Math.max(statistics[b]["percentiles"][1]);
                      }
                    }else{
                      // min/max
                      for (let b in statistics){
                        min = Math.min(statistics[b]["min"]);
                        max = Math.max(statistics[b]["max"]);
                      }
                    }
                    params.rescale = encodeURIComponent(`${min},${max}`);              
                }else{
                    console.warn("Cannot find min/max statistics for dataset, setting to -1,1");
                    params.rescale = encodeURIComponent("-1,1");
                }
                
                params.size = TILESIZE;
                params.cache = Math.floor(Math.random() * 1000000); // cache bust
                if (meta.task.crop) params.crop = 1;
                tileUrl = Utils.buildUrlWithQuery(tileUrl, params);
            }else{
                let params = { size: TILESIZE, cache: Math.floor(Math.random() * 1000000) };
                if (meta.task.crop) params.crop = 1;
                tileUrl = Utils.buildUrlWithQuery(tileUrl, params);
            }

            const layer = Leaflet.tileLayer(tileUrl, {
                  bounds,
                  minZoom: 0,
                  maxZoom: maxzoom + 99,
                  maxNativeZoom: maxzoom - 1,
                  tileSize: TILESIZE,
                  tms: scheme === 'tms',
                  opacity: this.state.opacity / 100,
                  detectRetina: true,
                  zIndex: this.typeZIndex(type, zIndexGroup),
                });
            
            // Associate metadata with this layer
            let thermal = typeof(mres) === 'object' && mres.band_descriptions && 
                          Array.isArray(mres.band_descriptions) && mres.band_descriptions.length > 0 &&
                          mres.band_descriptions[0].indexOf("lwir") !== -1;

            meta.name = this.typeToHuman(type, this.props.thermal || thermal);
            meta.icon = this.typeToIcon(type, this.props.thermal || thermal);
            meta.type = type;
            meta.raster = true;
            meta.zIndexGroup = zIndexGroup;
            meta.autoExpand = this.taskCount === 1 && type === this.props.mapType;
            meta.metaUrl = metaUrl;
            meta.unitForward = unitForward;
            meta.unitBackward = unitBackward;
            if (this.taskCount > 1){
              // Assign to a group
              meta.group = {id: meta.task.id, name: meta.task.name};
            }
            layer[Symbol.for("meta")] = meta;
            layer[Symbol.for("tile-meta")] = mres;

            const iou = this.ious[meta.task.id] || 0;
            if (forceAddLayers || prevSelectedLayers.indexOf(layerId(layer)) !== -1){
              if (type === this.props.mapType && iou <= IOU_THRESHOLD){
                layer.addTo(this.map);
              }
            }

            // Show 3D switch button only if we have a single orthophoto
            if (this.taskCount === 1){
              this.setState({singleTask: meta.task});
            }

            // For some reason, getLatLng is not defined for tileLayer?
            // We need this function if other code calls layer.openPopup()
            const self = this;
            layer.getLatLng = function(){
              let latlng = self.lastClickedLatLng ? 
                            self.lastClickedLatLng : 
                            this.options.bounds.getCenter();
              return latlng;
            };

            // Additional layer methods
            layer.show = function(){
              if (!self.map.hasLayer(this)) self.map.addLayer(this);
              else this.getContainer().style.display = '';
            };
            layer.hide = function(){
              this.getContainer().style.display = 'none';
            };
            layer.isHidden = function(){
              if (!this.getContainer()) return false;
              return this.getContainer().style.display === 'none';
            };
            layer.setZIndex = function(z){
              if (this._originalZ === undefined) this._originalZ = this.options.zIndex;
              this.options.zIndex = z;
              this._updateZIndex();
            };
            layer.restoreZIndex = function(){
              if (this._originalZ !== undefined){
                this.setZIndex(this._originalZ);
              }
            };
            layer.bringToFront = function(){
              this.setZIndex(this.options.zIndex + 10000);
            };

            var popup = L.DomUtil.create('div', 'infoWindow');

            popup.innerHTML = `<div class="title">
                                    ${Utils.escapeHtml(name)}
                                </div>
                                <div class="popup-opacity-slider">Opacity: <input id="layerOpacity" class="opacity" type="range" value="${layer.options.opacity}" min="0" max="1" step="0.01" /></div>
                                <div>Bounds: [${layer.options.bounds.toBBoxString().split(",").join(", ")}]</div>
                                <div class="popup-download-assets loading">
                                  <i class="fa loading fa-spin fa-sync fa-spin fa-fw"></i>
                                </div>

                                <button
                                    onclick="location.href='${this.tdPopupButtonUrl(meta.task)}';"
                                    type="button"
                                    class="switchModeButton btn btn-sm btn-secondary">
                                    <i class="fa fa-cube"></i> 3D
                                </button>`;

            layer.bindPopup(popup);

            $('#layerOpacity', popup).on('change input', function() {
                layer.setOpacity($('#layerOpacity', popup).val());
            });
            
            this.setState(update(this.state, {
                imageryLayers: {$push: [layer]}
            }));

            let mapBounds = this.mapBounds || Leaflet.latLngBounds();
            mapBounds.extend(bounds);
            this.mapBounds = mapBounds;

            // Add camera shots layer if available
            if (meta.task && meta.task.camera_shots && !this.addedCameraShots[meta.task.id]){
                var camIcon = L.icon({
                  iconUrl: "/static/app/js/icons/marker-camera.png",
                  iconSize: [41, 46],
                  iconAnchor: [17, 46],
                });
                
                const shotsLayer = new L.MarkersCanvas();
                $.getJSON(meta.task.camera_shots)
                  .done((shots) => {
                    if (shots.type === 'FeatureCollection'){
                      let markers = [];

                      shots.features.forEach(s => {
                        let marker = L.marker(
                          [s.geometry.coordinates[1], s.geometry.coordinates[0]],
                          { icon: camIcon }
                        );
                        markers.push(marker);

                        if (s.properties && s.properties.filename){
                          let root = null;
                          const lazyrender = () => {
                              if (!root) root = document.createElement("div");
                              ReactDOM.render(<ImagePopup task={meta.task} feature={s} public={this.props.public}/>, root);
                              return root;
                          }

                          marker.bindPopup(L.popup(
                              {
                                  lazyrender,
                                  maxHeight: 450,
                                  minWidth: 320
                              }));
                        }
                      });

                      shotsLayer.addMarkers(markers, this.map);
                    }
                  });
                shotsLayer[Symbol.for("meta")] = {
                  name: _("Cameras"), 
                  icon: "fa fa-camera fa-fw",
                  zIndexGroup
                };
                if (this.taskCount > 1){
                  // Assign to a group
                  shotsLayer[Symbol.for("meta")].group = {id: meta.task.id, name: meta.task.name};
                }

                this.setState(update(this.state, {
                    overlays: {$push: [shotsLayer]}
                }));

                this.addedCameraShots[meta.task.id] = true;
            }

            // Add ground control points layer if available
            if (meta.task && meta.task.ground_control_points && !this.addedGroundControlPoints){
                const gcpIcon = L.icon({
                  iconUrl: "/static/app/js/icons/marker-gcp.png",
                  iconSize: [41, 46],
                  iconAnchor: [17, 46],
                });
                
                const gcpLayer = new L.MarkersCanvas();
                $.getJSON(meta.task.ground_control_points)
                  .done((gcps) => {
                    if (gcps.type === 'FeatureCollection'){
                      let markers = [];

                      gcps.features.forEach(gcp => {
                        let marker = L.marker(
                          [gcp.geometry.coordinates[1], gcp.geometry.coordinates[0]],
                          { icon: gcpIcon }
                        );
                        markers.push(marker);

                        if (gcp.properties && gcp.properties.observations){
                          let root = null;
                          const lazyrender = () => {
                                if (!root) root = document.createElement("div");
                                ReactDOM.render(<GCPPopup task={meta.task} feature={gcp}/>, root);
                                return root;
                          }

                          marker.bindPopup(L.popup(
                              {
                                  lazyrender,
                                  maxHeight: 450,
                                  minWidth: 320
                              }));
                        }
                      });

                      gcpLayer.addMarkers(markers, this.map);
                    }
                  });
                gcpLayer[Symbol.for("meta")] = {
                  name: _("Ground Control Points"), 
                  icon: "far fa-dot-circle fa-fw",
                  zIndexGroup
                };
                
                if (this.taskCount > 1){
                  // Assign to a group
                  gcpLayer[Symbol.for("meta")].group = {id: meta.task.id, name: meta.task.name};
                }

                this.setState(update(this.state, {
                    overlays: {$push: [gcpLayer]}
                }));

                this.addedGroundControlPoints = true;
            }

            done();
          })
          .fail((_, __, err) => done(err))
        );
      }, err => {
        if (err){
          if (err !== "abort"){
              this.setState({error: err.message || JSON.stringify(err)});
          }
          reject();
        }else resolve();
      });
    });
  }

  componentDidMount() {
    const { showBackground, tiles } = this.props;

    this.map = Leaflet.map(this.container, {
      scrollWheelZoom: true,
      positionControl: false,
      zoomControl: false,
      minZoom: 0,
      maxZoom: 24
    });

    this.map.on('viewreset', this.layerVisibilityCheck);
    this.map.on('zoomstart', this.layerVisibilityCheck);
    this.map.on('movestart', this.layerVisibilityCheck);

    // For some reason, in production this class is not added (but we need it)
    // leaflet bug?
    $(this.container).addClass("leaflet-touch");

    PluginsAPI.Map.onAddAnnotation(this.handleAddAnnotation);
    PluginsAPI.Map.onAnnotationDeleted(this.handleDeleteAnnotation);
    PluginsAPI.Map.onSideBySideChanged(this.handleSideBySideChange);

    PluginsAPI.Map.triggerWillAddControls({
        map: this.map,
        tiles,
        mapView: this
    });

    const decorateControlButton = (button, iconClass, title) => {
      if (!button) return;

      button.classList.add('map-control-button');
      if (title) {
        button.setAttribute('title', title);
        button.setAttribute('aria-label', title);
      }

      if (!button.querySelector('i')) {
        const icon = document.createElement('i');
        icon.className = iconClass;
        icon.setAttribute('aria-hidden', 'true');
        button.appendChild(icon);
      }
    };

    const UnitsCtrl = Leaflet.Control.extend({
      options: {
          position: 'bottomleft'
      },
  
      onAdd: function () {
          this.container = Leaflet.DomUtil.create('div', 'leaflet-control-units-selection leaflet-control');
          Leaflet.DomEvent.disableClickPropagation(this.container);
          ReactDOM.render(<UnitSelector />, this.container);
          return this.container;
      }
    });
    new UnitsCtrl().addTo(this.map);

    //add zoom control with your options
    let zoomControl = Leaflet.control.zoom({
         position:'bottomleft'
    }).addTo(this.map);

    if (showBackground) {
      this.basemaps = {};
      
      Basemaps.forEach((src, idx) => {
        const { url, ...props } = src;
        const tileProps = Utils.clone(props);
        tileProps.maxNativeZoom = tileProps.maxZoom;
        tileProps.maxZoom = tileProps.maxZoom + 99;
        const layer = L.tileLayer(url, tileProps);

        if (idx === 0) {
          layer.addTo(this.map);
        }

        this.basemaps[props.label] = layer;
      });

      const customLayer = L.layerGroup();
      customLayer.on("add", a => {
        const defaultCustomBm = window.localStorage.getItem('lastCustomBasemap') || 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}';
      
        let url = window.prompt([_('Enter a tile URL template. Valid coordinates are:'),
_('{z}, {x}, {y} for Z/X/Y tile scheme'),
_('{-y} for flipped TMS-style Y coordinates'),
'',
_('Example:'),
'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}'].join("\n"), defaultCustomBm);
        
        if (url){
          customLayer.clearLayers();
          const l = L.tileLayer(url, {
            maxNativeZoom: 24,
            maxZoom: 99,
            minZoom: 0
          });
          customLayer.addLayer(l);
          l.bringToBack();
          window.localStorage.setItem('lastCustomBasemap', url);
        }
      });
      this.basemaps[_("Custom")] = customLayer;
      this.basemaps[_("None")] = L.layerGroup();
    }

    this.layersControl = new LayersControl({
        layers: this.state.imageryLayers,
        overlays: this.state.overlays,
        annotations: this.state.annotations
    }).addTo(this.map);

    this.autolayers = Leaflet.control.autolayers({
      overlays: {},
      selectedOverlays: [],
      baseLayers: this.basemaps
    }).addTo(this.map);

    const basemapButton = this.autolayers && this.autolayers._container ?
      this.autolayers._container.querySelector('.leaflet-control-layers-toggle') : null;
    decorateControlButton(basemapButton, 'fa fa-map', _('Basemaps'));

    // Drag & Drop overlays
    const addDnDZone = (container, opts) => {
        const mapTempLayerDrop = new Dropzone(container, opts);
        mapTempLayerDrop.on("addedfile", (file) => {
          this.setState({showLoading: true});
          const addLayerFromFile = overlay => {
            const layerSource = overlay && overlay.file_url ?
              (cb => this.fetchDesignOverlay(overlay, cb)) :
              (cb => addTempLayer(file, cb));

            layerSource((err, tempLayer, filename) => {
            if (!err){
              tempLayer.addTo(this.map);
              tempLayer[Symbol.for("meta")] = overlay && overlay.id ?
                {name: overlay.name, designOverlay: true, source: overlay} :
                {name: filename};
              this.setState(update(this.state, {
                 overlays: {$push: [tempLayer]}
              }));
              const farAway = overlay && overlay.details && overlay.details.far_away_m;
              if (farAway){
                this.setState({ error: interpolate(_("%(name)s is %(distance)s km away from the survey, so its coordinate system is probably not EPSG:%(epsg)s. Change it on the dashboard, under Overlays."), {
                  name: overlay.name,
                  distance: Math.round(farAway / 1000),
                  epsg: overlay.epsg || 4326
                }) });
              }else{
                //zoom to all features
                this.map.fitBounds(tempLayer.getBounds());
              }
            }else{
              this.setState({ error: err.message || JSON.stringify(err) });
            }
    
            this.setState({showLoading: false});
            });
          };

          // Only the server can read drawings
          if (opts.persistProjectOverlay || /\.dxf$/i.test(file.name)){
            this.uploadDesignOverlay(file, (err, overlay) => {
              if (err){
                this.setState({ error: err.message || JSON.stringify(err), showLoading: false });
              }else{
                addLayerFromFile(overlay);
              }
            });
          }else{
            addLayerFromFile();
          }
        });
        mapTempLayerDrop.on("error", (file) => {
          mapTempLayerDrop.removeFile(file);
        });
    };

    addDnDZone(this.container, {url : "/", clickable : false});

    const AddOverlayCtrl = Leaflet.Control.extend({
        options: {
            position: 'topright'
        },
    
        onAdd: function () {
            this.container = Leaflet.DomUtil.create('div', 'leaflet-control-add-overlay leaflet-bar leaflet-control');
            Leaflet.DomEvent.disableClickPropagation(this.container);
            const btn = Leaflet.DomUtil.create('a', 'leaflet-control-add-overlay-button leaflet-bar-part theme-secondary');
            const overlayTitle = _("Add a design overlay to this project");
            btn.setAttribute("href", "javascript:void(0);");
            decorateControlButton(btn, 'fa fa-plus', overlayTitle);

            this.container.append(btn);
            addDnDZone(btn, {url: "/", clickable: true, persistProjectOverlay: true});
            
            return this.container;
        }
    });
    if (this.props.permissions.indexOf("change") !== -1 || this.props.publicEdit){
      new AddOverlayCtrl().addTo(this.map);
    }
    this.loadDesignOverlays();

    const AddFieldPhotoCtrl = Leaflet.Control.extend({
        options: {
            position: 'topright'
        },

        onAdd: () => {
            const container = Leaflet.DomUtil.create('div', 'leaflet-control-add-field-photo leaflet-bar leaflet-control');
            Leaflet.DomEvent.disableClickPropagation(container);
            const btn = Leaflet.DomUtil.create('a', 'leaflet-control-add-field-photo-button leaflet-bar-part theme-secondary');
            btn.setAttribute("href", "javascript:void(0);");
            decorateControlButton(btn, 'fa fa-camera', _("Add a field photo to this project"));
            Leaflet.DomEvent.on(btn, 'click', Leaflet.DomEvent.stop);
            Leaflet.DomEvent.on(btn, 'click', this.startFieldPhotoCapture);
            container.append(btn);
            return container;
        }
    });
    if (this.props.permissions.indexOf("change") !== -1 || this.props.publicEdit){
      new AddFieldPhotoCtrl().addTo(this.map);
    }
    this.loadFieldPhotos();

    if (this.props.permissions.indexOf("change") !== -1){
      const updateCropArea = geojson => {
        // Find tasks IDs
        const taskMap = {};
        const requests = [];
        if (!geojson) geojson = '';

        // Crop affects all tasks in the map
        for (let layer of this.state.imageryLayers){
          if (layer._map){
            const meta = layer[Symbol.for("meta")];
            const task = meta.task;
            if (!taskMap[task.id]){
              requests.push($.ajax({
                url: `/api/projects/${task.project}/tasks/${task.id}/`,
                contentType: 'application/json',
                data: JSON.stringify({
                  crop: geojson
                }),
                dataType: 'json',
                type: 'PATCH'
              }));
              taskMap[task.id] = meta;
            }
          }
        }

        Promise.all(requests)
          .then(responses => {
            if (!Array.isArray(responses)){
              responses = [responses];
            }

            // Update task in meta and tiles objects
            responses.forEach(task => {
              if (!task) return;

              const meta = taskMap[task.id];
              meta.task = task;

              for (let i = 0; i < this.props.tiles.length; i++){
                const tile = this.props.tiles[i];
                if (tile.meta && tile.meta.task.id === task.id){
                  tile.meta.task = task;                  
                }
              }
            });
            
            this.loadImageryLayers();
          })
          .catch(e => {
            this.setState({error: _("Cannot set cropping area. Check your internet connection.")});
            console.error(e);
          }).finally(() => {
            setTimeout(() => {
              this.cropButton.deletePolygon({triggerEvents: false, fade: true});
            }, 1000);
          });
      };

      this.cropButton = new CropButton({
        position:'topright',
        color:'#fff',
        pulse: true,
        willCrop: () => {
          this.removeSideBySideCtrl();
          let foundCrop = false;

          for (let layer of this.state.imageryLayers){
            const meta = layer[Symbol.for("meta")];
            if (meta.task.crop){
              foundCrop = true;
              break;
            }
          }
          
          if (foundCrop){
            if (window.confirm(_('Are you sure you want to set a new crop area?'))){
              updateCropArea(null);
            }else{
              // Stop crop button from toggling
              return true;
            }
          }
        },
        onPolygonChange: updateCropArea
      });
      this.map.addControl(this.cropButton);
    }

    this.map.fitBounds([
     [13.772919746115805,
     45.664640939831735],
     [13.772825784981254,
     45.664591558975154]]);
    this.map.attributionControl.setPrefix("");

    this.setState({showLoading: true});
    this.loadImageryLayers(true).then(() => {
        this.setState({showLoading: false});
        this.map.fitBounds(this.mapBounds);

        this.map.on('click', e => {
          if (e.originalEvent && e.originalEvent._webodmSuppressMapClick) return;
          if (PluginsAPI.Map.handleClick(e)) return;
          if (this.sideBySideCtrl) return;
          
          // Find first visible tile layer at the selected coordinates 
          for (let layer of this.state.imageryLayers){
            if (layer._map && !layer.isHidden() && layer.options.bounds.contains(e.latlng)){
              this.lastClickedLatLng = this.map.mouseEventToLatLng(e.originalEvent);
              if (layer.getPopup && layer.getPopup()){
                this.updatePopupFor(layer);
                layer.openPopup();
              }
              break;
            }
          }
        }).on('popupopen', e => {
            // Load task assets links in popup
            if (e.popup && e.popup._source && e.popup._content && !e.popup.options.lazyrender){
                const infoWindow = e.popup._content;
                if (typeof infoWindow === 'string') return;
                
                const $downloadAssets = $(".popup-download-assets", infoWindow);
                if ($downloadAssets.length > 0 && $downloadAssets.hasClass('loading')){
                  const {id, project} = (e.popup._source[Symbol.for("meta")] || {}).task;
                  
                  $.getJSON(`/api/projects/${project}/tasks/${id}/`)
                  .done(task => {
                    if (task){
                      let hideItems = [];
                      if (this.props.permissions.indexOf("change") === -1){
                        if (task.crop){
                          hideItems = ["all.zip", "backup.zip"];
                        }else{
                          hideItems = ["backup.zip"];
                        }
                      }

                      ReactDOM.render(<AssetDownloadButtons task={task} 
                                      showLabel={false} 
                                      buttonClass="btn-secondary"
                                      hideItems={hideItems} 
                                      modalContainer={this.modalContainer} />, $downloadAssets.get(0));
                    }
                  })
                  .fail(() => {
                      $downloadAssets.append($(_("Error: cannot load assets list.")));
                  })
                  .always(() => {
                      $downloadAssets.removeClass('loading');
                  });
                }
            }

            if (e.popup && e.popup.options.lazyrender){
                e.popup.setContent(e.popup.options.lazyrender());
            }
        });
    }).catch(e => {
        this.setState({showLoading: false, error: e.message});
    });
    
    PluginsAPI.Map.triggerDidAddControls({
      map: this.map,
      tiles: tiles,
      controls:{
        autolayers: this.autolayers,
        zoom: zoomControl
      }
    });

    PluginsAPI.Map.triggerAddActionButton({
      map: this.map,
      tiles
    }, (button) => {
      this.setState(update(this.state, {
        pluginActionButtons: {$push: [button]}
      }));
    });
  }

  handleAddAnnotation = (layer, name, task, stored) => {
      const zIndexGroup = this.zIndexGroupMap[task.id] || 1;
      
      const meta = {
        name: name || "", 
        icon: "fa fa-sticky-note fa-fw",
        zIndexGroup
      };

      if (this.taskCount > 1 && task){
        meta.group = {id: task.id, name: task.name};
        
        if (stored){
          // Only show annotations for top-most tasks
          if (this.ious[task.id] >= 0.01){
            PluginsAPI.Map.toggleAnnotation(layer, false);
          }
        }
      }
      layer[Symbol.for("meta")] = meta;

      this.setState(update(this.state, {
        annotations: {$push: [layer]}
     }));
  }

  handleDeleteAnnotation = (layer) => {
    this.setState({annotations: this.state.annotations.filter(l => l !== layer)});
  }

  handleSideBySideChange = (layer, side) => {
    let { rightLayers, imageryLayers } = this.state;

    imageryLayers.forEach(l => l.restoreZIndex());

    rightLayers = rightLayers.filter(l => l !== layer);
    if (side){
      rightLayers.push(layer);
    }
    rightLayers.forEach(l => l.bringToFront());

    this.setState({rightLayers});

    // Make sure to reset clipping
    imageryLayers.forEach(l => {
      let container = l.getContainer();
      if (container) container.style.clip = '';
    });

    if (rightLayers.length > 0){
      if (!this.sideBySideCtrl){
        this.sideBySideCtrl = L.control.sideBySide([], rightLayers).addTo(this.map);
      }else{
        this.sideBySideCtrl.setRightLayers(rightLayers);
      }
    }else{
      this.removeSideBySideCtrl();
    }
  }

  removeSideBySideCtrl = () => {
    if (this.sideBySideCtrl){
      this.sideBySideCtrl.remove();
      this.sideBySideCtrl = null;
    }
  }

  layerVisibilityCheck = () => {
    // Check if imageryLayers are invisible and remove them to prevent tiles from loading
    this.state.imageryLayers.forEach(layer => {
      if (layer.isHidden()) this.map.removeLayer(layer);
    }); 
  }

  componentDidUpdate(prevProps, prevState) {
    if (prevProps.mapType === 'orthophoto' && this.props.mapType !== 'orthophoto' && this.state.monitoringComparison){
      this.clearMonitoringComparison();
    }

    this.state.imageryLayers.forEach(imageryLayer => {
      imageryLayer.setOpacity(this.state.opacity / 100);
      this.updatePopupFor(imageryLayer);
    });

    if (this.layersControl && prevProps.mapType !== this.props.mapType){
      PluginsAPI.Map.mapTypeChanged(this.props.mapType, this.taskCount === 1);
    }

    if (this.layersControl && (prevState.imageryLayers !== this.state.imageryLayers ||
                            prevState.overlays !== this.state.overlays ||
                            prevState.annotations !== this.state.annotations)){
      this.updateLayersControl();
    }
  }

  updateLayersControl = () => {
    this.layersControl.update(this.state.imageryLayers, this.state.overlays, this.state.annotations);
  }

  componentWillUnmount() {
    this.map.remove();
    this.map.off('viewreset', this.layerVisibilityCheck);
    this.map.off('zoomstart', this.layerVisibilityCheck);
    this.map.off('movestart', this.layerVisibilityCheck);

    if (this.tileJsonRequests) {
      this.tileJsonRequests.forEach(tileJsonRequest => tileJsonRequest.abort());
      this.tileJsonRequests = [];
    }

    PluginsAPI.Map.offAddAnnotation(this.handleAddAnnotation);
    PluginsAPI.Map.offAnnotationDeleted(this.handleAddAnnotation);
    PluginsAPI.Map.offSideBySideChanged(this.handleSideBySideChange);
  }

  handleMapMouseDown(e){
    // Make sure the share popup closes
    if (this.shareButton) this.shareButton.hidePopup();
  }

  render() {
    return (
      <div style={{height: "100%"}} className="map">
        <div className="map-modal-container" ref={(domNode) => this.modalContainer = domNode}></div>

        <ErrorMessage bind={[this, 'error']} />
        <div className="opacity-slider theme-secondary hidden-xs">
            <div className="opacity-slider-label">{_("Opacity:")}</div> <input type="range" className="opacity" step="1" value={this.state.opacity} onChange={this.updateOpacity} />
        </div>

        <Standby 
            message={_("Loading...")}
            show={this.state.showLoading}
            />
            
        <div 
          style={{height: "100%"}}
          ref={(domNode) => (this.container = domNode)}
          onMouseDown={this.handleMapMouseDown}
        />

        <div className="actionButtons">
          
          {this.state.pluginActionButtons.map((button, i) => <div key={i}>{button}</div>)}
          <MonitoringCompareButton
            task={this.state.singleTask}
            project={this.props.project}
            public={this.props.public}
            mapType={this.props.mapType}
            comparison={this.state.monitoringComparison}
            onApply={this.applyMonitoringComparison}
            onClear={this.clearMonitoringComparison}
          />
          {((this.state.singleTask || this.props.project) && this.props.shareButtons && !this.props.public) ? 
            <ShareButton 
              ref={(ref) => { this.shareButton = ref; }}
              task={this.state.singleTask}
              project={this.props.project}
              popupPlacement="bottom"
              linksTarget="map"
              queryParams={{t: this.props.mapType}}
            />
          : ""}
          
          <SwitchModeButton 
            task={this.state.singleTask}
            type="mapToModel" 
            public={this.props.public} />
        </div>
      </div>
    );
  }
}

export default Map;
