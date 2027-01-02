import '../css/ProjectDeliveryPanel.scss';
import React from 'react';
import PropTypes from 'prop-types';
import $ from 'jquery';

import csrf from '../django/csrf';
import Utils from '../classes/Utils';
import { _ } from '../classes/gettext';
import ClientSharesPanel from './ClientSharesPanel';

const SIGNOFF_FIELDS = [
  'deliverables_reviewed',
  'human_reviewed',
  'report_reviewed',
  'client_share_reviewed',
  'legal_disclaimer_reviewed'
];

const STATUS_ICONS = {
  ok: 'fa-check-circle',
  warning: 'fa-exclamation-triangle',
  blocked: 'fa-times-circle',
  manual: 'fa-hand-paper'
};

class ProjectDeliveryPanel extends React.Component {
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
      saving: false,
      error: '',
      readiness: null,
      notes: '',
      template: '',
      client: this.savedClient()
    };
  }

  componentDidMount(){
    this.refresh();
  }

  componentWillUnmount(){
    this.disposed = true;
    [this.loadRequest, this.saveRequest].forEach(request => {
      if (request && request.abort) request.abort();
    });
  }

  clientKey = () => `report_client_${this.props.projectId}`;

  // Remembered in this browser, so that the next report has the same name
  savedClient = () => {
    try{
      return localStorage.getItem(this.clientKey()) || '';
    }catch(e){
      return '';
    }
  }

  handleClientChange = e => {
    const client = e.target.value;
    this.setState({client});
    try{
      localStorage.setItem(this.clientKey(), client);
    }catch(e){
      // Not remembered, the report still gets the name
    }
  }

  url = () => `/api/projects/${this.props.projectId}/commercial/readiness`;

  refresh = () => {
    // Keep notes that are being written
    const { readiness, notes } = this.state;
    const keepNotes = readiness && notes !== readiness.manual_signoff.notes;

    if (this.loadRequest && this.loadRequest.abort) this.loadRequest.abort();
    this.setState({loading: true, error: ''});
    const request = this.loadRequest = $.getJSON(this.url())
      .done(readiness => {
        if (this.disposed || this.loadRequest !== request) return;
        this.setState(prevState => ({
          readiness,
          notes: keepNotes ? prevState.notes : readiness.manual_signoff.notes
        }));
      })
      .fail(jqXHR => {
        if (this.disposed || this.loadRequest !== request) return;
        this.setState({error: Utils.responseError(jqXHR, _('Cannot load the delivery checklist.'))});
      })
      .always(() => {
        if (this.disposed || this.loadRequest !== request) return;
        this.setState({loading: false});
      });
  }

  save = changes => {
    if (!this.props.canEdit || this.state.saving) return;
    this.setState({saving: true, error: ''});
    this.saveRequest = $.ajax({
      url: this.url(),
      type: 'PATCH',
      contentType: 'application/json',
      headers: {
        [csrf.header]: csrf.token
      },
      data: JSON.stringify(changes)
    }).done(readiness => {
      if (this.disposed) return;
      this.setState({readiness});
    }).fail(jqXHR => {
      if (this.disposed) return;
      this.setState({error: Utils.responseError(jqXHR, _('Cannot save the delivery checklist.'))});
    }).always(() => {
      if (!this.disposed) this.setState({saving: false});
    });
  }

  documentUrl = (path, params = {}) => {
    const query = {...params};
    if (this.state.template) query.template = this.state.template;
    if (this.state.client.trim()) query.client = this.state.client.trim();
    const search = Object.keys(query).map(key => `${key}=${encodeURIComponent(query[key])}`).join('&');
    return `/api/projects/${this.props.projectId}/${path}${search ? `?${search}` : ''}`;
  }

  renderItem = item => {
    const isSignoff = SIGNOFF_FIELDS.indexOf(item.key) !== -1;
    const inputId = `delivery-${this.props.projectId}-${item.key}`;
    const signoff = this.state.readiness.manual_signoff;

    return (
      <li key={item.key} className={`delivery-item delivery-item--${item.status}`}>
        {isSignoff && this.props.canEdit ?
          <input type="checkbox" id={inputId} checked={!!signoff[item.key]} disabled={this.state.saving}
                 onChange={e => this.save({[item.key]: e.target.checked})} />
        : <i aria-hidden="true" className={`fa fa-fw ${STATUS_ICONS[item.status] || 'fa-circle'}`}></i>}
        <div>
          {isSignoff ? <label htmlFor={inputId}>{item.title}</label> : <strong>{item.title}</strong>}
          <div className="delivery-item__detail">{item.status === 'ok' ? item.detail : (item.remediation || item.detail)}</div>
        </div>
      </li>
    );
  }

  renderChecklist(){
    const { readiness, saving, notes } = this.state;
    const { canEdit, projectId } = this.props;
    const checks = readiness.checklist.filter(item => SIGNOFF_FIELDS.indexOf(item.key) === -1);
    const signoffs = readiness.checklist.filter(item => SIGNOFF_FIELDS.indexOf(item.key) !== -1);
    const signoff = readiness.manual_signoff;

    return (
      <div>
        <div className="delivery-field">
          <label htmlFor={`delivery-package-${projectId}`}>{_('Package')}</label>
          <select id={`delivery-package-${projectId}`} className="form-control delivery-package" value={readiness.package.key}
                  disabled={!canEdit || saving} onChange={e => this.save({package: e.target.value})}>
            <option value="basic_orthomosaic">{_('Basic Orthomosaic')}</option>
            <option value="architecture_cad">{_('Architecture CAD Orthomosaic')}</option>
            <option value="agriculture_field">{_('Agriculture Field Analysis')}</option>
            <option value="solar_inspection">{_('Solar Panel Inspection')}</option>
          </select>
          <div className="delivery-item__detail">{readiness.package.description}</div>
        </div>

        <div className="delivery-columns">
          <div>
            <h5>{_('Automatic checks')}</h5>
            <ul className="delivery-list">{checks.map(this.renderItem)}</ul>
          </div>
          <div>
            <h5>{_('Sign-off')}</h5>
            <ul className="delivery-list">{signoffs.map(this.renderItem)}</ul>
            <div className="delivery-field">
              <label htmlFor={`delivery-notes-${projectId}`}>{_('Notes')}</label>
              <textarea id={`delivery-notes-${projectId}`} className="form-control" value={notes} disabled={!canEdit}
                        onChange={e => this.setState({notes: e.target.value})} />
              {canEdit && notes !== signoff.notes ?
                <button type="button" className="btn btn-primary btn-sm delivery-save-notes" disabled={saving} onClick={() => this.save({notes})}>
                  <i className="fa fa-save"></i> {_('Save notes')}
                </button>
              : ''}
            </div>
            {signoff.updated_by ? <div className="delivery-item__detail">{_('Last change:')} {signoff.updated_by}, {new Date(signoff.updated_at).toLocaleString()}</div> : ''}
          </div>
        </div>
      </div>
    );
  }

  render(){
    const { projectId, canEdit } = this.props;
    const { readiness, loading, saving, error, template, client } = this.state;

    return (
      <section className="delivery-panel" aria-labelledby={`delivery-title-${projectId}`} aria-busy={loading || saving}>
        <header className="delivery-header">
          <h4 id={`delivery-title-${projectId}`}>
            {_('Client delivery')}
            {readiness ? <span className={'delivery-badge ' + (readiness.ready ? 'is-ready' : 'is-open')}>
              {readiness.ready ? _('Ready') : _('Not ready')}
            </span> : ''}
          </h4>
          <button type="button" className="btn btn-default btn-xs" onClick={this.refresh} disabled={loading || saving}>
            <i className="fa fa-sync"></i> {_('Refresh')}
          </button>
        </header>

        {error ? <div className="alert alert-warning" role="alert">{error}</div> : ''}
        {readiness ? this.renderChecklist() : (loading ? <div role="status"><i className="fa fa-circle-notch fa-spin"></i> {_('Loading delivery checklist...')}</div> : '')}

        <h5>{_('Report and files')}</h5>
        <div className="delivery-documents">
          <div className="delivery-field">
            <label htmlFor={`delivery-template-${projectId}`}>{_('Report type')}</label>
            <select id={`delivery-template-${projectId}`} className="form-control delivery-template" value={template}
                    onChange={e => this.setState({template: e.target.value})}>
              <option value="">{_('Match the package')}</option>
              <option value="general">{_('General progress')}</option>
              <option value="architecture_cad">{_('Architecture / Construction')}</option>
              <option value="agriculture_field">{_('Agriculture field analysis')}</option>
              <option value="solar_inspection">{_('Solar inspection')}</option>
            </select>
          </div>
          <div className="delivery-field">
            <label htmlFor={`delivery-client-${projectId}`}>{_('Prepared for')}</label>
            <input type="text" id={`delivery-client-${projectId}`} className="form-control delivery-client" value={client} maxLength="120"
                   placeholder={_('Client name')} onChange={this.handleClientChange} />
          </div>
          <a className="btn btn-primary btn-sm delivery-report" target="_blank" rel="noopener noreferrer" href={this.documentUrl('reports/progress', {format: 'pdf'})}>
            <i className="fa fa-file-pdf"></i> {_('Open PDF report')}
          </a>
          <a className="btn btn-default btn-sm delivery-download" href={this.documentUrl('delivery/export')}>
            <i className="fa fa-file-archive"></i> {_('Download delivery ZIP')}
          </a>
        </div>
        <div className="delivery-item__detail">{_('The PDF has your logo, maps, saved measurements, the latest published comparison, open issues and field photos. Administrators can change the logo and organization name under Administration, Brand, and the color under Theme.')}</div>
        <div className="delivery-item__detail">{_('The ZIP holds the PDF report, its data, checklist, issues, maps, elevation files, overlays and field photos. It can be very large.')}</div>

        {canEdit ? <ClientSharesPanel projectId={projectId} onChanged={this.refresh} /> : ''}
      </section>
    );
  }
}

export default ProjectDeliveryPanel;
