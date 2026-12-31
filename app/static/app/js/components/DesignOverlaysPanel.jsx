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

  render(){
    const { canEdit, projectId } = this.props;
    const { overlays, loading, busy, error } = this.state;

    return (
      <section className="delivery-panel design-overlays-panel" aria-labelledby={`overlays-title-${projectId}`} aria-busy={loading || busy}>
        <header className="delivery-header">
          <h4 id={`overlays-title-${projectId}`}>{_('Design overlays')}</h4>
          {canEdit ? <label className={'btn btn-primary btn-xs' + (busy ? ' disabled' : '')}>
            <i className={'fa ' + (busy ? 'fa-circle-notch fa-spin' : 'fa-plus')}></i> {_('Add overlay')}
            <input type="file" className="sr-only" accept=".geojson,.json,.zip" disabled={busy} onChange={this.upload} />
          </label> : ''}
        </header>
        <div className="delivery-item__detail">{_('Plans drawn over the project maps, as GeoJSON or a zipped Shapefile.')}</div>
        {error ? <div className="alert alert-warning" role="alert">{error}</div> : ''}

        {loading ? <div role="status"><i className="fa fa-circle-notch fa-spin"></i> {_('Loading design overlays...')}</div> :
          (overlays.length ? <ul className="delivery-list">
            {overlays.map(overlay => <li key={overlay.id} className="design-overlay">
              <div>
                <strong>{overlay.name}</strong>
                <div className="delivery-item__detail">{overlay.source_filename} · {overlay.created_by} · {new Date(overlay.created_at).toLocaleDateString()}</div>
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
