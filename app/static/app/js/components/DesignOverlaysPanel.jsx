import '../css/ProjectDeliveryPanel.scss';
import React from 'react';
import PropTypes from 'prop-types';
import $ from 'jquery';

import csrf from '../django/csrf';
import Utils from '../classes/Utils';
import { _, interpolate } from '../classes/gettext';

class DesignOverlaysPanel extends React.Component {
  static defaultProps = {
    canEdit: false
  };

  static propTypes = {
    projectId: PropTypes.oneOfType([PropTypes.number, PropTypes.string]).isRequired,
    canEdit: PropTypes.bool
  };

  constructor(props){
    super(props);
    this.state = {
      loading: true,
      busy: false,
      error: '',
      overlays: []
    };
  }

  componentDidMount(){
    this.loadRequest = $.getJSON(this.url())
      .done(overlays => {
        if (!this.disposed) this.setState({overlays});
      })
      .fail(jqXHR => {
        if (!this.disposed) this.setState({error: Utils.responseError(jqXHR, _('Cannot load design overlays'))});
      })
      .always(() => {
        if (!this.disposed) this.setState({loading: false});
      });
  }

  componentWillUnmount(){
    this.disposed = true;
    if (this.loadRequest && this.loadRequest.abort) this.loadRequest.abort();
  }

  url = id => `/api/projects/${this.props.projectId}/design-overlays/${id ? `${id}/` : ''}`;

  request = (options, onDone, errorMessage) => {
    this.setState({busy: true, error: ''});
    $.ajax({
      ...options,
      headers: {
        [csrf.header]: csrf.token
      }
    }).done(result => {
      if (!this.disposed) onDone(result);
    }).fail(jqXHR => {
      if (!this.disposed) this.setState({error: Utils.responseError(jqXHR, errorMessage)});
    }).always(() => {
      if (!this.disposed) this.setState({busy: false});
    });
  }

  upload = e => {
    const input = e.target;
    const file = input.files && input.files[0];
    if (!file || this.state.busy) return;

    const data = new FormData();
    data.append('file', file);
    data.append('name', file.name.replace(/\.[^/.]+$/, ''));
    input.value = '';

    this.request({url: this.url(), type: 'POST', data, processData: false, contentType: false}, overlay => {
      this.setState(prevState => ({overlays: [overlay].concat(prevState.overlays)}));
    }, _('Cannot save design overlay.'));
  }

  remove = overlay => {
    if (this.state.busy) return;
    if (!window.confirm(interpolate(_('Delete the design overlay "%(name)s"? It will disappear from the project maps.'), {name: overlay.name}))) return;
    this.request({url: this.url(overlay.id), type: 'DELETE'}, () => {
      this.setState(prevState => ({overlays: prevState.overlays.filter(item => item.id !== overlay.id)}));
    }, _('Cannot delete design overlay.'));
  }

  saveEpsg = (overlay, value) => {
    const epsg = parseInt(value, 10);
    if (this.state.busy || !epsg || epsg === overlay.epsg) return;

    this.request({
      url: this.url(overlay.id),
      type: 'PATCH',
      contentType: 'application/json',
      data: JSON.stringify({epsg})
    }, changed => {
      this.setState(prevState => ({overlays: prevState.overlays.map(item => item.id === changed.id ? changed : item)}));
    }, _('Cannot change the coordinate system.'));
  }

  heights = overlay => {
    const layers = ((overlay.details || {}).layers || []).filter(layer => layer.has_heights);
    if (!layers.length) return _('No heights: drawn on the map only');
    return interpolate(_('Heights from %(min)s to %(max)s m'), {
      min: Math.min(...layers.map(layer => layer.min_height)),
      max: Math.max(...layers.map(layer => layer.max_height))
    });
  }

  render(){
    const { canEdit, projectId } = this.props;
    const { overlays, loading, busy, error } = this.state;

    return (
      <section className="delivery-panel design-overlays-panel" aria-labelledby={`overlays-title-${projectId}`} aria-busy={loading || busy}>
        <header className="delivery-header">
          <h4 id={`overlays-title-${projectId}`}>{_('Design overlays')}</h4>
          {canEdit ? <label className={'btn btn-primary btn-xs' + (busy ? ' disabled' : '')}>
            <i className={'fa ' + (busy ? 'fa-circle-notch fa-spin' : 'fa-plus')}></i> {_('Add overlay')}
            <input type="file" className="sr-only" accept=".dxf,.geojson,.json,.zip" disabled={busy} onChange={this.upload} />
          </label> : ''}
        </header>
        <div className="delivery-item__detail">{_('Plans drawn over the project maps, as DXF, GeoJSON or a zipped Shapefile. With heights, they can be compared with the terrain: draw an area on the map, then choose "Compare with design".')}</div>
        {error ? <div className="alert alert-warning" role="alert">{error}</div> : ''}

        {loading ? <div role="status"><i className="fa fa-circle-notch fa-spin"></i> {_('Loading design overlays...')}</div> :
          (overlays.length ? <ul className="delivery-list">
            {overlays.map(overlay => <li key={overlay.id} className="design-overlay">
              <div>
                <strong>{overlay.name}</strong>
                <div className="delivery-item__detail">{overlay.source_filename} · {overlay.created_by} · {new Date(overlay.created_at).toLocaleDateString()}</div>
                {overlay.details ? <div className="delivery-item__detail">{this.heights(overlay)}</div> : ''}
                {overlay.extension === 'dxf' ? <form className="design-overlay__epsg" onSubmit={e => { e.preventDefault(); this.saveEpsg(overlay, e.target.elements.epsg.value); }}>
                  <label htmlFor={`overlay-epsg-${overlay.id}`}>{_('Coordinate system: EPSG')}</label>
                  <input key={overlay.epsg} id={`overlay-epsg-${overlay.id}`} name="epsg" type="number" min="1" className="form-control" defaultValue={overlay.epsg} disabled={!canEdit || busy} />
                  {canEdit ? <button type="submit" className="btn btn-default btn-sm" disabled={busy}>{_('Change')}</button> : ''}
                </form> : ''}
                {overlay.details && overlay.details.far_away_m ? <div className="alert alert-warning" role="alert">{interpolate(_('This design is %(distance)s km away from the surveys of this project. Its coordinate system is probably another one.'), {distance: Math.round(overlay.details.far_away_m / 1000)})}</div> : ''}
              </div>
              <div className="client-share__actions">
                <a className="btn btn-default btn-sm" href={overlay.file_url} download={overlay.source_filename} title={_('Download')} aria-label={`${_('Download')}: ${overlay.name}`}><i className="fa fa-download"></i></a>
                {canEdit ? <button type="button" className="btn btn-default btn-sm design-overlay__delete" disabled={busy} title={_('Delete')} aria-label={`${_('Delete')}: ${overlay.name}`} onClick={() => this.remove(overlay)}><i className="fa fa-trash"></i></button> : ''}
              </div>
            </li>)}
          </ul> : <div className="delivery-item__detail">{_('No design overlays yet')}</div>)}
      </section>
    );
  }
}

export default DesignOverlaysPanel;
