import React from 'react';
import { shallow } from 'enzyme';
import $ from 'jquery';

import ProjectDeliveryPanel from '../ProjectDeliveryPanel';
import ClientSharesPanel from '../ClientSharesPanel';
import DesignOverlaysPanel from '../DesignOverlaysPanel';
import ModelCheckPanel from '../ModelCheckPanel';

const completed = payload => {
  const request = {
    done: callback => { callback(payload); return request; },
    fail: () => request,
    always: callback => { callback(); return request; },
    abort: jest.fn()
  };
  return request;
};

const failed = jqXHR => {
  const request = {
    done: () => request,
    fail: callback => { callback(jqXHR); return request; },
    always: callback => { callback(); return request; },
    abort: jest.fn()
  };
  return request;
};

const readiness = {
  ready: false,
  package: {key: 'basic_orthomosaic', label: 'Basic', description: 'A map'},
  checklist: [
    {key: 'client_share', title: 'Expiring client share', status: 'blocked', detail: 'None', remediation: 'Create a link'},
    {key: 'human_reviewed', title: 'Human review completed', status: 'manual', detail: 'Required', remediation: 'Review it'}
  ],
  manual_signoff: {human_reviewed: false, notes: '', updated_by: null, updated_at: null}
};

const share = {
  id: 5,
  name: 'Review',
  role: 'viewer',
  enabled: true,
  expires_at: null,
  portal_url: 'http://localhost:8000/client/projects/abc/'
};

const event = value => ({target: {value}, preventDefault: () => {}});

describe('project delivery', () => {
  let ajax;

  beforeEach(() => {
    ajax = jest.spyOn($, 'ajax');
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  describe('<ProjectDeliveryPanel />', () => {
    beforeEach(() => {
      jest.spyOn($, 'getJSON').mockImplementation(() => completed(readiness));
    });

    it('saves sign-offs and the package', () => {
      ajax.mockImplementation(() => completed({...readiness, ready: true}));
      const wrapper = shallow(<ProjectDeliveryPanel projectId={7} canEdit={true} />);
      expect(wrapper.text()).toContain('Create a link');
      expect(wrapper.find('.delivery-badge').text()).toBe('Not ready');

      wrapper.find('input[type="checkbox"]').simulate('change', {target: {checked: true}});
      expect(ajax.mock.calls[0][0]).toMatchObject({url: '/api/projects/7/commercial/readiness', type: 'PATCH', data: '{"human_reviewed":true}'});
      expect(wrapper.find('.delivery-badge').text()).toBe('Ready');

      wrapper.find('select.delivery-package').simulate('change', event('solar_inspection'));
      expect(ajax.mock.calls[1][0].data).toBe('{"package":"solar_inspection"}');
    });

    it('keeps notes that are not saved yet', () => {
      const wrapper = shallow(<ProjectDeliveryPanel projectId={7} canEdit={true} />);
      wrapper.find('textarea').simulate('change', event('Call the client'));
      wrapper.instance().refresh();
      expect(wrapper.find('textarea').prop('value')).toBe('Call the client');
      expect(wrapper.find('.delivery-save-notes')).toHaveLength(1);
    });

    it('uses the report type for the report and the ZIP', () => {
      const wrapper = shallow(<ProjectDeliveryPanel projectId={7} />);
      expect(wrapper.find('a.delivery-download').prop('href')).toBe('/api/projects/7/delivery/export');
      wrapper.find('select.delivery-template').simulate('change', event('architecture_cad'));
      expect(wrapper.find('a.delivery-report').prop('href')).toBe('/api/projects/7/reports/progress?format=html&template=architecture_cad');
      expect(wrapper.find('a.delivery-download').prop('href')).toBe('/api/projects/7/delivery/export?template=architecture_cad');
    });

    it('is read-only for people who cannot change the project', () => {
      const wrapper = shallow(<ProjectDeliveryPanel projectId={7} canEdit={false} />);
      expect(wrapper.find('input[type="checkbox"]')).toHaveLength(0);
      expect(wrapper.find('select.delivery-package').prop('disabled')).toBe(true);
      expect(wrapper.find(ClientSharesPanel)).toHaveLength(0);
    });
  });

  describe('<ClientSharesPanel />', () => {
    beforeEach(() => {
      jest.spyOn($, 'getJSON').mockImplementation(() => completed([share]));
    });

    it('creates links that expire at the end of the chosen day', () => {
      const onChanged = jest.fn();
      ajax.mockImplementation(() => completed({...share, id: 6, name: 'New'}));
      const wrapper = shallow(<ClientSharesPanel projectId={7} onChanged={onChanged} />);
      wrapper.find('#client-share-name-7').simulate('change', event(' New '));
      wrapper.find('#client-share-expires-7').simulate('change', event('2027-03-01'));
      wrapper.find('form').simulate('submit', event());

      expect(JSON.parse(ajax.mock.calls[0][0].data)).toEqual({
        name: 'New', role: 'viewer', expires_at: new Date('2027-03-01T23:59:59').toISOString()
      });
      expect(wrapper.find('.client-share')).toHaveLength(2);
      expect(onChanged).toHaveBeenCalledTimes(1);
    });

    it('needs a name', () => {
      const wrapper = shallow(<ClientSharesPanel projectId={7} />);
      wrapper.find('form').simulate('submit', event());
      expect(ajax).not.toHaveBeenCalled();
      expect(wrapper.find('[role="alert"]')).toHaveLength(1);
    });

    it('turns links off, and only saves a date on request', () => {
      ajax.mockImplementation(options => completed({...share, ...JSON.parse(options.data)}));
      const wrapper = shallow(<ClientSharesPanel projectId={7} />);
      wrapper.find('.client-share__expires').simulate('change', event('0002-03-01'));
      expect(ajax).not.toHaveBeenCalled();
      wrapper.find('.client-share__expires').simulate('change', event('2099-03-01'));
      wrapper.find('.client-share__save-expiry').simulate('click');
      expect(ajax).toHaveBeenCalledTimes(1);
      expect(wrapper.find('.client-share__save-expiry')).toHaveLength(0);

      wrapper.find('.client-share__toggle').simulate('click');
      expect(ajax.mock.calls[1][0].data).toBe('{"enabled":false}');
      expect(wrapper.find('.delivery-badge').text()).toBe('Off');
    });

    it('asks before deleting and shows server errors', () => {
      const confirm = jest.spyOn(window, 'confirm').mockReturnValue(false);
      const wrapper = shallow(<ClientSharesPanel projectId={7} />);
      wrapper.find('.client-share__delete').simulate('click');
      expect(ajax).not.toHaveBeenCalled();

      confirm.mockReturnValue(true);
      ajax.mockImplementation(() => failed({responseJSON: {detail: 'Not found.'}}));
      wrapper.find('.client-share__delete').simulate('click');
      expect(wrapper.find('[role="alert"]').text()).toBe('Not found.');
      expect(wrapper.find('.client-share')).toHaveLength(1);
    });
  });

  it('shows the heights of a drawing and changes its coordinate system', () => {
    const overlay = {id: 4, name: 'Platform', extension: 'dxf', epsg: 32740, source_filename: 'platform.dxf', file_url: '/x', created_by: 'admin', created_at: '2027-01-02T00:00:00Z',
      details: {has_heights: true, far_away_m: 812000, layers: [{name: 'A', has_heights: true, min_height: 58, max_height: 60}, {name: 'B', has_heights: true, min_height: 59, max_height: 63.5}, {name: 'C', has_heights: false}]}};
    jest.spyOn($, 'getJSON').mockImplementation(() => completed([overlay]));
    const ajax = jest.spyOn($, 'ajax').mockImplementation(() => completed({...overlay, epsg: 3337, details: {...overlay.details, far_away_m: null}}));
    const wrapper = shallow(<DesignOverlaysPanel projectId={7} canEdit={true} />);
    expect(wrapper.find('.design-overlay').text()).toContain('Heights from');
    expect(wrapper.find('.design-overlay .alert')).toHaveLength(1);

    const submit = value => wrapper.find('.design-overlay__epsg').simulate('submit', {preventDefault: () => {}, target: {elements: {epsg: {value}}}});
    submit('32740');
    expect(ajax).not.toHaveBeenCalled();
    submit('3337');
    expect(ajax.mock.calls[0][0]).toMatchObject({url: '/api/projects/7/design-overlays/4/', type: 'PATCH', data: '{"epsg":3337}'});
    expect(wrapper.find('.design-overlay .alert')).toHaveLength(0);
  });

  it('lists and deletes design overlays', () => {
    const overlay = {id: 3, name: 'Site plan', source_filename: 'plan.geojson', file_url: '/media/plan.geojson', created_by: 'admin', created_at: '2026-12-01T00:00:00Z'};
    jest.spyOn($, 'getJSON').mockImplementation(() => completed([overlay]));
    jest.spyOn(window, 'confirm').mockReturnValue(true);
    ajax.mockImplementation(() => completed());

    expect(shallow(<DesignOverlaysPanel projectId={7} />).find('.design-overlay__delete')).toHaveLength(0);
    const wrapper = shallow(<DesignOverlaysPanel projectId={7} canEdit={true} />);
    wrapper.find('.design-overlay__delete').simulate('click');
    expect(ajax.mock.calls[0][0]).toMatchObject({url: '/api/projects/7/design-overlays/3/', type: 'DELETE'});
    expect(wrapper.find('.design-overlay')).toHaveLength(0);
  });

  it('shows missing 3D files', () => {
    jest.spyOn($, 'getJSON').mockImplementation(() => completed({
      status: 'needs_attention',
      warnings: ['Point cloud asset is missing.'],
      assets: [{asset: 'textured_model.glb', listed: true, exists: true, size: 2000}, {asset: 'georeferenced_model.laz', listed: false, exists: false, size: null}]
    }));
    const wrapper = shallow(<ModelCheckPanel task={{id: 'abc', project: 7}} />);
    expect($.getJSON).toHaveBeenCalledWith('/api/projects/7/tasks/abc/3d/qa');
    expect(wrapper.text()).toContain('Needs attention');
    expect(wrapper.text()).toContain('Not available');
    expect(wrapper.text()).toContain('Point cloud asset is missing.');
  });
});
