import React from 'react';
import $ from 'jquery';
import csrf from '../django/csrf';
import Utils from '../classes/Utils';
import { _, interpolate } from '../classes/gettext';
import AIIssueDetectionPanel from './AIIssueDetectionPanel';

const DEFAULT_FORM = {
  title: '',
  description: '',
  issue_type: 'annotation',
  priority: 'medium',
  status: 'open'
};

class ProjectIssuesPanel extends React.Component {
  constructor(props){
    super(props);

    this.updateRequests = {};

    this.state = {
      loading: true,
      saving: false,
      updatingIssueIds: [],
      error: '',
      issues: [],
      showAIReview: false,
      editingIssueId: null,
      form: {...DEFAULT_FORM}
    };
  }

  componentDidMount(){
    this.refresh();
  }

  componentWillUnmount(){
    this.disposed = true;
    if (this.loadRequest) this.loadRequest.abort();
    if (this.saveRequest) this.saveRequest.abort();
    Object.keys(this.updateRequests).forEach(issueId => {
      const request = this.updateRequests[issueId];
      if (request && request.abort) request.abort();
    });
  }

  refresh = () => {
    this.setState({loading: true, error: ''});
    this.loadRequest = $.getJSON(`/api/projects/${this.props.projectId}/issues/`)
      .done(json => {
        this.setState({issues: json.results || json});
      })
      .fail((_, __, error) => {
        this.setState({error: error || _('Cannot load issues')});
      })
      .always(() => {
        this.setState({loading: false});
      });
  }

  setFormValue = field => e => {
    this.setState({
      form: {
        ...this.state.form,
        [field]: e.target.value
      }
    });
  }

  createIssue = e => {
    e.preventDefault();
    if (!this.props.canEdit) return;
    if (!this.state.form.title.trim()) {
      this.setState({error: _('Title is required')});
      return;
    }

    const { editingIssueId } = this.state;
    const data = {...this.state.form};
    // The status has its own control in the list
    if (editingIssueId !== null) delete data.status;

    this.setState({saving: true, error: ''});
    this.saveRequest = $.ajax({
      url: `/api/projects/${this.props.projectId}/issues/${editingIssueId !== null ? `${editingIssueId}/` : ''}`,
      type: editingIssueId !== null ? 'PATCH' : 'POST',
      contentType: 'application/json',
      headers: {
        [csrf.header]: csrf.token
      },
      data: JSON.stringify(data)
    }).done(issue => {
      if (this.disposed) return;
      this.setState(prevState => ({
        issues: editingIssueId !== null ?
          prevState.issues.map(item => item.id === issue.id ? issue : item) :
          [issue].concat(prevState.issues),
        form: {...DEFAULT_FORM},
        editingIssueId: null
      }));
    }).fail((jqXHR) => {
      if (this.disposed) return;
      this.setState({error: Utils.responseError(jqXHR, editingIssueId !== null ? _('Cannot update issue') : _('Cannot create issue'))});
    }).always(() => {
      if (!this.disposed) this.setState({saving: false});
    });
  }

  editIssue = issue => () => {
    if (!this.props.canEdit || this.state.saving) return;
    this.setState({
      editingIssueId: issue.id,
      form: {
        title: issue.title,
        description: issue.description || '',
        issue_type: issue.issue_type,
        priority: issue.priority,
        status: issue.status
      }
    });
    if (this.titleInput) this.titleInput.focus();
  }

  cancelEdit = () => {
    this.setState({editingIssueId: null, form: {...DEFAULT_FORM}});
  }

  deleteIssue = issue => () => {
    const issueId = String(issue.id);
    if (!this.props.canEdit || this.state.saving || this.updateRequests[issueId]) return;
    if (!window.confirm(interpolate(_('Delete the issue "%(title)s"? This cannot be undone.'), {title: issue.title}))) return;

    this.setState(prevState => ({updatingIssueIds: prevState.updatingIssueIds.concat(issueId), error: ''}));
    const request = this.updateRequests[issueId] = $.ajax({
      url: `/api/projects/${this.props.projectId}/issues/${issue.id}/`,
      type: 'DELETE',
      headers: {
        [csrf.header]: csrf.token
      }
    });
    request.done(() => {
      if (this.disposed) return;
      this.setState(prevState => ({
        issues: prevState.issues.filter(item => item.id !== issue.id),
        ...(prevState.editingIssueId === issue.id ? {editingIssueId: null, form: {...DEFAULT_FORM}} : {})
      }));
    }).fail(jqXHR => {
      if (this.disposed) return;
      this.setState({error: Utils.responseError(jqXHR, _('Cannot delete issue'))});
    }).always(() => {
      if (this.disposed) return;
      delete this.updateRequests[issueId];
      this.setState(prevState => ({updatingIssueIds: prevState.updatingIssueIds.filter(id => id !== issueId)}));
    });
  }

  updateIssueStatus = issue => e => {
    if (!this.props.canEdit) return;
    const issueId = String(issue.id);
    if (this.updateRequests[issueId]) return;
    const status = e.target.value;
    if (status === issue.status) return;

    this.setState(prevState => ({
      updatingIssueIds: prevState.updatingIssueIds.concat(issueId),
      error: ''
    }));
    const request = $.ajax({
      url: `/api/projects/${this.props.projectId}/issues/${issue.id}/`,
      type: 'PATCH',
      contentType: 'application/json',
      headers: {
        [csrf.header]: csrf.token
      },
      data: JSON.stringify({status})
    });
    this.updateRequests[issueId] = request;
    request.done(updated => {
      if (this.disposed || this.updateRequests[issueId] !== request) return;
      this.setState(prevState => ({
        issues: prevState.issues.map(item => item.id === updated.id ? updated : item)
      }));
    }).fail((jqXHR) => {
      if (this.disposed || this.updateRequests[issueId] !== request) return;
      this.setState({error: jqXHR.responseText || _('Cannot update issue')});
    }).always(() => {
      if (this.disposed || this.updateRequests[issueId] !== request) return;
      delete this.updateRequests[issueId];
      this.setState(prevState => ({
        updatingIssueIds: prevState.updatingIssueIds.filter(id => id !== issueId)
      }));
    });
  }

  toggleAIReview = () => {
    if (!this.props.canEdit) return;
    this.setState({showAIReview: !this.state.showAIReview});
  }

  handleAIIssuesCreated = issues => {
    if (!issues.length) return;
    this.setState(prevState => {
      const existingIds = new Set(prevState.issues.map(issue => issue.id));
      return {issues: issues.filter(issue => !existingIds.has(issue.id)).concat(prevState.issues)};
    });
  }

  renderIssue(issue){
    const updating = this.state.updatingIssueIds.indexOf(String(issue.id)) !== -1;
    return (
      <li className="project-issue-item" key={issue.id}>
        <div className="project-issue-item__main">
          <div className="project-issue-item__title">{issue.title}</div>
          {issue.description ? <div className="project-issue-item__description">{issue.description}</div> : ''}
          <div className="project-issue-item__meta">
            <span>{issue.issue_type}</span>
            <span>{issue.priority}</span>
            {issue.task_name ? <span>{issue.task_name}</span> : ''}
            {issue.created_by ? <span>{issue.created_by}</span> : ''}
          </div>
        </div>
        <select
          value={issue.status}
          onChange={this.updateIssueStatus(issue)}
          className="form-control project-issue-item__status"
          disabled={!this.props.canEdit || updating}
          aria-busy={updating}
          aria-label={`${_('Status')}: ${issue.title}`}
        >
          <option value="open">{_('Open')}</option>
          <option value="in_review">{_('In Review')}</option>
          <option value="resolved">{_('Resolved')}</option>
          <option value="closed">{_('Closed')}</option>
        </select>
        {this.props.canEdit ?
          <div className="project-issue-item__actions">
            <button type="button" className="btn btn-default btn-sm project-issue-edit" title={_('Edit')} aria-label={`${_('Edit')}: ${issue.title}`} disabled={updating || this.state.saving} onClick={this.editIssue(issue)}><i className="fa fa-pencil-alt"></i></button>
            <button type="button" className="btn btn-default btn-sm project-issue-delete" title={_('Delete')} aria-label={`${_('Delete')}: ${issue.title}`} disabled={updating || this.state.saving} onClick={this.deleteIssue(issue)}><i className="fa fa-trash"></i></button>
          </div>
        : ''}
      </li>
    );
  }

  render(){
    const canEdit = this.props.canEdit;

    return (
      <section className="project-issues-panel" aria-labelledby={`project-issues-${this.props.projectId}`} aria-busy={this.state.loading || this.state.saving}>
        <div className="project-issues-panel__header">
          <h4 id={`project-issues-${this.props.projectId}`}>{_('Issues and Annotations')}</h4>
          <div className="project-issues-panel__actions">
            {canEdit ?
              <button type="button" className={'btn btn-xs ai-review-toggle ' + (this.state.showAIReview ? 'btn-primary' : 'btn-default')} onClick={this.toggleAIReview} aria-expanded={this.state.showAIReview} aria-controls={`ai-issue-review-${this.props.projectId}`}>
                <i className="fa fa-search"></i> {_('AI Review')}
              </button>
            : ''}
            <button type="button" className="btn btn-default btn-xs" onClick={this.refresh} disabled={this.state.loading} title={_('Refresh')}>
              <i className="fa fa-refresh"></i> {_('Refresh')}
            </button>
          </div>
        </div>

        {this.state.error ? <div className="alert alert-warning" role="alert">{this.state.error}</div> : ''}

        {canEdit && this.state.showAIReview ?
          <AIIssueDetectionPanel
            projectId={this.props.projectId}
            onIssuesCreated={this.handleAIIssuesCreated}
          />
        : ''}

        {canEdit ?
          <form className="project-issue-form" onSubmit={this.createIssue}>
            <label className="sr-only" htmlFor={`issue-title-${this.props.projectId}`}>{_('Issue title')}</label>
            <input id={`issue-title-${this.props.projectId}`} className="form-control" value={this.state.form.title} onChange={this.setFormValue('title')} placeholder={_('Issue title')} ref={domNode => { this.titleInput = domNode; }} required />
            <label className="sr-only" htmlFor={`issue-notes-${this.props.projectId}`}>{_('Notes')}</label>
            <textarea id={`issue-notes-${this.props.projectId}`} className="form-control" value={this.state.form.description} onChange={this.setFormValue('description')} placeholder={_('Notes')} />
            <div className="project-issue-form__row">
              <label className="sr-only" htmlFor={`issue-type-${this.props.projectId}`}>{_('Issue type')}</label>
              <select id={`issue-type-${this.props.projectId}`} className="form-control" value={this.state.form.issue_type} onChange={this.setFormValue('issue_type')}>
                <option value="annotation">{_('Annotation')}</option>
                <option value="change">{_('Change')}</option>
                <option value="defect">{_('Defect')}</option>
                <option value="progress">{_('Progress')}</option>
              </select>
              <label className="sr-only" htmlFor={`issue-priority-${this.props.projectId}`}>{_('Priority')}</label>
              <select id={`issue-priority-${this.props.projectId}`} className="form-control" value={this.state.form.priority} onChange={this.setFormValue('priority')}>
                <option value="low">{_('Low')}</option>
                <option value="medium">{_('Medium')}</option>
                <option value="high">{_('High')}</option>
                <option value="critical">{_('Critical')}</option>
              </select>
              <button className="btn btn-primary" type="submit" disabled={this.state.saving}>
                {this.state.editingIssueId !== null ? <span><i className="fa fa-save"></i> {_('Save Changes')}</span> : <span><i className="fa fa-plus"></i> {_('Add')}</span>}
              </button>
              {this.state.editingIssueId !== null ? <button className="btn btn-default project-issue-cancel" type="button" disabled={this.state.saving} onClick={this.cancelEdit}>{_('Cancel')}</button> : ''}
            </div>
          </form>
        : ''}

        {this.state.loading ?
          <div className="text-center" role="status"><i aria-hidden="true" className="fa fa-circle-notch fa-spin"></i> {_('Loading issues...')}</div>
        :
          <ul className="project-issue-list" aria-live="polite">
            {this.state.issues.length ? this.state.issues.map(issue => this.renderIssue(issue)) : <li className="project-issue-empty">{_('No issues yet')}</li>}
          </ul>}
      </section>
    );
  }
}

export default ProjectIssuesPanel;
