import '../css/ProjectDeliveryPanel.scss';
import React from 'react';
import PropTypes from 'prop-types';
import $ from 'jquery';

import csrf from '../django/csrf';
import Utils from '../classes/Utils';
import { _, interpolate } from '../classes/gettext';
import ClipboardInput from './ClipboardInput';

const DEFAULT_EXPIRY_DAYS = 30;

const toDateInput = date => {
  const pad = value => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
};

const defaultExpiry = () => {
  const date = new Date();
  date.setDate(date.getDate() + DEFAULT_EXPIRY_DAYS);
  return toDateInput(date);
};

// Links stay valid until the end of the chosen day, in the user's time zone
const toExpiryValue = value => value ? new Date(`${value}T23:59:59`).toISOString() : null;

class ClientSharesPanel extends React.Component {
  static defaultProps = {
    onChanged: () => {}
  };

  static propTypes = {
    projectId: PropTypes.oneOfType([PropTypes.number, PropTypes.string]).isRequired,
    onChanged: PropTypes.func
  };

  constructor(props){
    super(props);
    this.state = {
      loading: true,
      busy: false,
      error: '',
      shares: [],
      name: '',
      role: 'viewer',
      expires: defaultExpiry(),
      expiryDrafts: {}
    };
  }

  componentDidMount(){
    this.loadRequest = $.getJSON(this.url())
      .done(shares => {
        if (!this.disposed) this.setState({shares});
      })
      .fail(jqXHR => {
        if (!this.disposed) this.setState({error: Utils.responseError(jqXHR, _('Cannot load client links.'))});
      })
      .always(() => {
        if (!this.disposed) this.setState({loading: false});
      });
  }

  componentWillUnmount(){
    this.disposed = true;
    if (this.loadRequest && this.loadRequest.abort) this.loadRequest.abort();
  }

  url = id => `/api/projects/${this.props.projectId}/client-shares/${id ? `${id}/` : ''}`;

  request = (type, id, data, onDone, errorMessage) => {
    if (this.state.busy) return;
    this.setState({busy: true, error: ''});
    $.ajax({
      url: this.url(id),
      type,
      contentType: 'application/json',
      headers: {
        [csrf.header]: csrf.token
      },
      data: data ? JSON.stringify(data) : undefined
    }).done(result => {
      if (this.disposed) return;
      onDone(result);
      this.props.onChanged();
    }).fail(jqXHR => {
      if (!this.disposed) this.setState({error: Utils.responseError(jqXHR, errorMessage)});
    }).always(() => {
      if (!this.disposed) this.setState({busy: false});
    });
  }

  create = e => {
    e.preventDefault();
    const { name, role, expires } = this.state;
    if (!name.trim()){
      this.setState({error: _('Name is required')});
      return;
    }
    this.request('POST', null, {name: name.trim(), role, expires_at: toExpiryValue(expires)}, share => {
      this.setState(prevState => ({shares: [share].concat(prevState.shares), name: '', expires: defaultExpiry()}));
    }, _('Cannot create the client link.'));
  }

  update = (share, changes) => {
    this.request('PATCH', share.id, changes, updated => {
      this.setState(prevState => ({shares: prevState.shares.map(item => item.id === updated.id ? updated : item)}));
    }, _('Cannot change the client link.'));
  }

  // Dates change with every typed digit, so they are only saved on request
  setExpiryDraft = (share, value) => {
    this.setState(prevState => ({expiryDrafts: {...prevState.expiryDrafts, [share.id]: value}}));
  }

  saveExpiry = share => {
    const value = this.state.expiryDrafts[share.id];
    this.request('PATCH', share.id, {expires_at: toExpiryValue(value)}, updated => {
      this.setState(prevState => {
        const expiryDrafts = {...prevState.expiryDrafts};
        delete expiryDrafts[share.id];
        return {expiryDrafts, shares: prevState.shares.map(item => item.id === updated.id ? updated : item)};
      });
    }, _('Cannot change the client link.'));
  }

  remove = share => {
    if (!window.confirm(interpolate(_('Delete the client link "%(name)s"? Comments left through it will be deleted too. Turn the link off instead to keep them.'), {name: share.name}))) return;
    this.request('DELETE', share.id, null, () => {
      this.setState(prevState => ({shares: prevState.shares.filter(item => item.id !== share.id)}));
    }, _('Cannot delete the client link.'));
  }

  renderShare = share => {
    const { busy } = this.state;
    const expired = share.expires_at && new Date(share.expires_at) <= new Date();
    const savedExpiry = share.expires_at ? toDateInput(new Date(share.expires_at)) : '';
    const draft = this.state.expiryDrafts[share.id];
    const expires = draft !== undefined ? draft : savedExpiry;
    const status = !share.enabled ? _('Off') : (expired ? _('Expired') : _('Active'));

    return (
      <li key={share.id} className="client-share">
        <div className="client-share__title">
          <strong>{share.name}</strong>
          <span className={'delivery-badge ' + (share.enabled && !expired ? 'is-ready' : 'is-open')}>{status}</span>
        </div>
        {share.portal_url ? <ClipboardInput type="text" className="form-control client-share__url" readOnly={true} value={share.portal_url} aria-label={_('Client link')} /> : ''}
        <div className="client-share__controls">
          <label>{_('Access')}
            <select className="form-control client-share__role" value={share.role} disabled={busy} onChange={e => this.update(share, {role: e.target.value})}>
              <option value="viewer">{_('View only')}</option>
              <option value="reviewer">{_('View and comment')}</option>
            </select>
          </label>
          <label>{_('Valid until')}
            <input type="date" className="form-control client-share__expires" disabled={busy}
                   value={expires} onChange={e => this.setExpiryDraft(share, e.target.value)} />
          </label>
          <div className="client-share__actions">
            {expires !== savedExpiry ? <button type="button" className="btn btn-primary btn-sm client-share__save-expiry" disabled={busy} onClick={() => this.saveExpiry(share)}>
              <i className="fa fa-save"></i> {_('Save date')}
            </button> : ''}
            {share.enabled && !expired && share.portal_url ? <a className="btn btn-default btn-sm" href={share.portal_url} target="_blank" rel="noopener noreferrer">
              <i className="fa fa-external-link-alt"></i> {_('Open')}
            </a> : ''}
            <button type="button" className="btn btn-default btn-sm client-share__toggle" disabled={busy} onClick={() => this.update(share, {enabled: !share.enabled})}>
              <i className="fa fa-power-off"></i> {share.enabled ? _('Turn off') : _('Turn on')}
            </button>
            <button type="button" className="btn btn-default btn-sm client-share__delete" disabled={busy} title={_('Delete')} aria-label={`${_('Delete')}: ${share.name}`} onClick={() => this.remove(share)}>
              <i className="fa fa-trash"></i>
            </button>
          </div>
        </div>
      </li>
    );
  }

  render(){
    const { projectId } = this.props;
    const { shares, loading, busy, error, name, role, expires } = this.state;

    return (
      <div className="client-shares" aria-busy={loading || busy}>
        <h5>{_('Client links')}</h5>
        <div className="delivery-item__detail">{_('Anyone with an active link can see this project without an account. Click a link to copy it. Leave the date empty for a link that never expires.')}</div>
        {error ? <div className="alert alert-warning" role="alert">{error}</div> : ''}

        <form className="client-share-form" onSubmit={this.create}>
          <label htmlFor={`client-share-name-${projectId}`}>{_('Name')}
            <input id={`client-share-name-${projectId}`} className="form-control" maxLength={255} value={name}
                   placeholder={_('For example: Client review')} onChange={e => this.setState({name: e.target.value})} />
          </label>
          <label htmlFor={`client-share-role-${projectId}`}>{_('Access')}
            <select id={`client-share-role-${projectId}`} className="form-control" value={role} onChange={e => this.setState({role: e.target.value})}>
              <option value="viewer">{_('View only')}</option>
              <option value="reviewer">{_('View and comment')}</option>
            </select>
          </label>
          <label htmlFor={`client-share-expires-${projectId}`}>{_('Valid until')}
            <input id={`client-share-expires-${projectId}`} type="date" className="form-control" value={expires}
                   onChange={e => this.setState({expires: e.target.value})} />
          </label>
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy || loading}>
            <i className="fa fa-plus"></i> {_('Create link')}
          </button>
        </form>

        {loading ? <div role="status"><i className="fa fa-circle-notch fa-spin"></i> {_('Loading client links...')}</div> :
          (shares.length ? <ul className="delivery-list">{shares.map(this.renderShare)}</ul> : <div className="delivery-item__detail">{_('No client links yet')}</div>)}
      </div>
    );
  }
}

export default ClientSharesPanel;
