import '../css/ProjectDeliveryPanel.scss';
import React from 'react';
import PropTypes from 'prop-types';
import $ from 'jquery';

import Utils from '../classes/Utils';
import { _ } from '../classes/gettext';

class ModelCheckPanel extends React.Component {
  static propTypes = {
    task: PropTypes.object.isRequired
  };

  constructor(props){
    super(props);
    this.state = {loading: true, error: '', qa: null};
  }

  componentDidMount(){
    const { task } = this.props;
    this.request = $.getJSON(`/api/projects/${task.project}/tasks/${task.id}/3d/qa`)
      .done(qa => {
        if (!this.disposed) this.setState({qa});
      })
      .fail(jqXHR => {
        if (!this.disposed) this.setState({error: Utils.responseError(jqXHR, _('Cannot check the 3D model.'))});
      })
      .always(() => {
        if (!this.disposed) this.setState({loading: false});
      });
  }

  componentWillUnmount(){
    this.disposed = true;
    if (this.request && this.request.abort) this.request.abort();
  }

  render(){
    const { loading, error, qa } = this.state;
    if (loading) return (<div className="delivery-panel" role="status"><i className="fa fa-circle-notch fa-spin"></i> {_('Checking 3D model...')}</div>);
    if (error) return (<div className="alert alert-warning" role="alert">{error}</div>);

    const labels = {
      ready: _('Ready'),
      needs_attention: _('Needs attention'),
      missing: _('No 3D files')
    };

    return (
      <section className="delivery-panel model-check-panel">
        <header className="delivery-header">
          <h4>{_('3D model check')} <span className={'delivery-badge ' + (qa.status === 'ready' ? 'is-ready' : 'is-open')}>{labels[qa.status] || qa.status}</span></h4>
        </header>
        <ul className="delivery-list">
          {qa.assets.map(asset => {
            // Some files are packed on request, so they are listed but not on disk yet
            const available = asset.exists || asset.listed;
            return (<li key={asset.asset} className={'delivery-item delivery-item--' + (available ? 'ok' : 'warning')}>
              <i aria-hidden="true" className={'fa fa-fw ' + (available ? 'fa-check-circle' : 'fa-minus-circle')}></i>
              <div>
                {asset.asset}
                <span className="delivery-item__detail"> {asset.exists ? Utils.bytesToSize(asset.size) : (asset.listed ? _('Created when you download it') : _('Not available'))}</span>
              </div>
            </li>);
          })}
        </ul>
        {qa.warnings.map(warning => <div key={warning} className="delivery-item__detail"><i aria-hidden="true" className="fa fa-exclamation-triangle"></i> {warning}</div>)}
      </section>
    );
  }
}

export default ModelCheckPanel;
