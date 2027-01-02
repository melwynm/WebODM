(function(){
  const load = () => Promise.all([
    PluginsAPI.SystemJS.import('React'),
    PluginsAPI.SystemJS.import('ReactDOM')
  ]);

  function getCSRFToken(){
    const name = 'csrftoken=';
    const decoded = decodeURIComponent(document.cookie || '');
    const parts = decoded.split(';');
    for (let i = 0; i < parts.length; i++){
      let c = parts[i].trim();
      if (c.indexOf(name) === 0){
        return c.substring(name.length);
      }
    }
    return null;
  }

  function formatDate(dateStr){
    if (!dateStr) return '-';
    try{
      const date = new Date(dateStr);
      if (!isNaN(date.getTime())){
        return date.toLocaleDateString();
      }
    }catch(err){
      return dateStr;
    }
    return dateStr;
  }

  function sanitizeFileName(name){
    if (!name) return 'mission';
    return name.replace(/[^a-z0-9\-_.]+/gi, '_');
  }

  load().then(function(modules){
    const React = modules[0].default || modules[0];
    const ReactDOM = modules[1].default || modules[1];
    const h = React.createElement;

    const DJI_DRONES = [
      ['DJI Pilot 2', [
        ['m3e', 'Mavic 3 Enterprise'],
        ['m3t', 'Mavic 3 Thermal'],
        ['m3m', 'Mavic 3 Multispectral'],
        ['m30', 'Matrice 30'],
        ['m30t', 'Matrice 30T'],
        ['m4e', 'Matrice 4E'],
        ['m4t', 'Matrice 4T']
      ]],
      ['DJI Fly', [
        ['mavic3', 'Mavic 3 / 3 Classic / 3 Pro'],
        ['air3', 'Air 3'],
        ['air3s', 'Air 3S'],
        ['mini4pro', 'Mini 4 Pro'],
        ['mini5pro', 'Mini 5 Pro']
      ]]
    ];

    const DJI_STEPS = {
      pilot: [
        'Copy the KMZ file to the remote controller with a USB cable or an SD card.',
        'In DJI Pilot 2, open Flight Route, choose to import a KMZ and select the file.',
        'Check the height, the lines and the camera on the map, then start the flight.'
      ],
      fly: [
        'In DJI Fly, save a small waypoint flight near the site. The app cannot import, so this one is replaced.',
        'Connect the phone or controller to a computer and open Android/data/dji.go.v5/files/waypoint (on iPhone: DJI Fly/wayline_mission).',
        'Open the newest folder, give your KMZ the exact name of the KMZ in it, and replace that file. Use one saved flight for each KMZ.',
        'Open the flight in DJI Fly and check the height and the points on the map before starting.'
      ]
    };

    const FLIGHT_COLORS = ['#2a78d6', '#d9730d', '#188038', '#b3261e', '#8e44ad', '#0b7a8a'];

    // Kept while the page is open, so the next plan starts from the same settings
    let lastDJISettings = {drone: 'm3e', height: '80', front_overlap: '80', side_overlap: '70', speed: '8', direction: ''};

    class DJIExport extends React.Component{
      constructor(props){
        super(props);
        this.state = {settings: lastDJISettings, plan: null, error: '', loading: true};
        this.request = 0;
      }

      componentDidMount(){
        this.load();
      }

      componentWillUnmount(){
        clearTimeout(this.timer);
        this.request++;
      }

      url(path){
        return `/api/plugins/mission_planner/project/${this.props.projectId}/missions/${this.props.mission.id}/dji${path}?` +
          new URLSearchParams(this.state.settings).toString();
      }

      change(field, value){
        const settings = Object.assign({}, this.state.settings, {[field]: value});
        lastDJISettings = settings;
        clearTimeout(this.timer);
        // An answer to the previous settings must not be shown for these
        this.request++;
        this.setState({settings: settings, loading: true});
        this.timer = setTimeout(() => this.load(), 400);
      }

      load(){
        const request = ++this.request;
        fetch(this.url(''), {credentials: 'same-origin'}).then(response => response.json().catch(() => ({})).then(json => {
          if (!response.ok) throw new Error(json.error || 'Unable to prepare the flight.');
          return json;
        })).then(plan => {
          if (request === this.request) this.setState({plan: plan, error: '', loading: false});
        }).catch(err => {
          if (request === this.request) this.setState({plan: null, error: err.message, loading: false});
        });
      }

      renderNumber(field, label, unit, extra){
        const id = 'mission-planner-dji-' + field;
        return h('div', {key: field, className: 'form-group'}, [
          h('label', {key: 'label', htmlFor: id}, `${label} (${unit})`),
          h('input', Object.assign({
            key: 'input',
            id: id,
            type: 'number',
            className: 'form-control',
            value: this.state.settings[field],
            onChange: (e) => this.change(field, e.target.value)
          }, extra))
        ]);
      }

      renderSketch(plan){
        const points = [].concat.apply([], plan.paths.concat(plan.outline));
        const lons = points.map(p => p[0]), lats = points.map(p => p[1]);
        const min = (list) => list.reduce((a, b) => Math.min(a, b)), max = (list) => list.reduce((a, b) => Math.max(a, b));
        const west = min(lons), north = max(lats);
        const shrink = Math.cos((north + min(lats)) / 2 * Math.PI / 180);
        const width = (max(lons) - west) * shrink, height = north - min(lats);
        const scale = 400 / Math.max(width, height, 1e-9);
        const place = (p) => [(p[0] - west) * shrink * scale, (north - p[1]) * scale];
        const text = (list) => list.map(p => place(p).map(v => v.toFixed(1)).join(',')).join(' ');
        const start = place(plan.paths[0][0]);

        return h('div', {key: 'sketch', className: 'mission-planner-dji-sketch'}, [
          h('svg', {
            key: 'svg',
            viewBox: `-12 -12 ${width * scale + 24} ${height * scale + 24}`,
            role: 'img',
            'aria-label': 'Flight lines, north is up'
          }, plan.outline.map((ring, i) => h('polygon', {
            key: 'area' + i, points: text(ring), fill: 'currentColor', fillOpacity: 0.12, stroke: 'currentColor', strokeOpacity: 0.5
          })).concat(plan.paths.map((path, i) => h('polyline', {
            key: 'path' + i, points: text(path), fill: 'none', stroke: FLIGHT_COLORS[i % FLIGHT_COLORS.length], strokeWidth: 2
          })), h('circle', {key: 'start', cx: start[0], cy: start[1], r: 6, fill: FLIGHT_COLORS[0]}))),
          h('small', {key: 'legend'}, 'North is up. The dot is the first point.' +
            (plan.paths.length > 1 ? ' Each colour is one flight.' : ''))
        ]);
      }

      renderPlan(plan){
        const facts = [
          ['Photos', plan.photos],
          ['Detail', `${plan.gsd} cm per pixel`],
          ['Flying time', `about ${Math.max(1, Math.round(plan.minutes))} min`],
          [plan.app === 'fly' ? 'Flights' : 'Batteries', plan.batteries],
          ['Distance', plan.distance >= 1000 ? `${(plan.distance / 1000).toFixed(1)} km` : `${plan.distance} m`],
          ['Photo every', `${plan.photo_spacing} m`]
        ];
        if (plan.area) facts.push(['Area', `${(plan.area / 10000).toFixed(2)} ha`]);
        if (plan.line_spacing) facts.push(['Lines', `${plan.lines}, ${plan.line_spacing} m apart`]);
        if (plan.direction !== null) facts.push(['Direction', `${plan.direction}\u00b0`]);

        return h('div', {key: 'plan', className: 'mission-planner-dji-plan' + (this.state.loading ? ' loading' : '')}, [
          this.renderSketch(plan),
          h('div', {key: 'facts', className: 'mission-planner-dji-facts'}, [
            h('table', {key: 'table', className: 'mission-planner-table'}, h('tbody', null, facts.map(f =>
              h('tr', {key: f[0]}, [h('td', {key: 'name'}, f[0]), h('td', {key: 'value'}, h('strong', null, f[1]))])
            ))),
            h('small', {key: 'note'}, 'Flying time leaves out the way to the first point and back.')
          ])
        ]);
      }

      render(){
        const { settings, plan, error, loading } = this.state;
        const ready = plan && !loading;
        return h('div', {className: 'mission-planner-dji'}, [
          h('p', {key: 'title'}, [
            h('button', {key: 'back', type: 'button', className: 'btn btn-xs btn-default', onClick: this.props.onClose},
              h('i', {className: 'fa fa-arrow-left'}), ' All plans'),
            h('strong', {key: 'name'}, ' ' + (this.props.mission.name || 'Untitled mission'))
          ]),
          h('div', {key: 'form', className: 'mission-planner-dji-form'}, [
            h('div', {key: 'drone', className: 'form-group'}, [
              h('label', {key: 'label', htmlFor: 'mission-planner-dji-drone'}, 'Drone'),
              h('select', {
                key: 'input',
                id: 'mission-planner-dji-drone',
                className: 'form-control',
                value: settings.drone,
                onChange: (e) => this.change('drone', e.target.value)
              }, DJI_DRONES.map(group => h('optgroup', {key: group[0], label: group[0]}, group[1].map(d =>
                h('option', {key: d[0], value: d[0]}, d[1])
              ))))
            ]),
            this.renderNumber('height', 'Height', 'm', {min: 15, max: 500}),
            this.renderNumber('speed', 'Speed', 'm/s', {min: 1, max: 15}),
            this.renderNumber('front_overlap', 'Front overlap', '%', {min: 50, max: 95}),
            this.renderNumber('side_overlap', 'Side overlap', '%', {min: 40, max: 95}),
            this.renderNumber('direction', 'Direction', '\u00b0', {min: 0, max: 179, placeholder: 'Automatic'})
          ]),
          error ? h('div', {key: 'error', className: 'alert alert-danger'}, error) : null,
          !plan && loading ? h('p', {key: 'loading'}, 'Preparing the flight\u2026') : null,
          plan ? this.renderPlan(plan) : null,
          plan ? h('ul', {key: 'warnings', className: 'mission-planner-dji-notes'}, plan.warnings.map((w, i) => h('li', {key: i}, w))) : null,
          plan ? h('p', {key: 'download'}, h('a', {
            className: 'btn btn-primary' + (ready ? '' : ' disabled'),
            href: ready ? this.url('/download') : undefined,
            'aria-disabled': !ready
          }, h('i', {className: 'fa fa-download'}), plan.paths.length > 1 ? ` Download ${plan.paths.length} flights (ZIP)` : ' Download flight (KMZ)')) : null,
          plan ? h('div', {key: 'steps'}, [
            h('strong', {key: 'title'}, 'On the controller'),
            h('ol', {key: 'list'}, DJI_STEPS[plan.app].map((s, i) => h('li', {key: i}, s)))
          ]) : null
        ]);
      }
    }

    class MissionPlannerManager extends React.Component{
      constructor(props){
        super(props);
        this.state = {
          open: false,
          projectId: null,
          missions: [],
          loading: false,
          error: '',
          saving: false,
          deleting: false,
          editingId: null,
          djiMission: null,
          form: {
            name: '',
            notes: '',
            captureDate: '',
            geometry: ''
          },
          fileName: ''
        };
        this.pendingFile = null;

        this.open = this.open.bind(this);
        this.close = this.close.bind(this);
        this.fetchMissions = this.fetchMissions.bind(this);
        this.handleChange = this.handleChange.bind(this);
        this.handleSubmit = this.handleSubmit.bind(this);
        this.handleDelete = this.handleDelete.bind(this);
        this.handleEdit = this.handleEdit.bind(this);
        this.resetForm = this.resetForm.bind(this);
        this.handleFileChange = this.handleFileChange.bind(this);
        this.downloadMission = this.downloadMission.bind(this);
        this.renderMissionTable = this.renderMissionTable.bind(this);
      }

      open(projectId){
        this.setState({
          open: true,
          projectId: projectId,
          missions: [],
          loading: true,
          error: '',
          saving: false,
          deleting: false,
          editingId: null,
          djiMission: null,
          form: {name: '', notes: '', captureDate: '', geometry: ''},
          fileName: ''
        }, this.fetchMissions);
      }

      close(){
        this.setState({open: false});
      }

      setError(message){
        this.setState({error: message || ''});
      }

      fetchMissions(){
        const projectId = this.state.projectId;
        if (!projectId) return;
        this.setState({loading: true});
        fetch(`/api/plugins/mission_planner/project/${projectId}/missions`, {
          credentials: 'same-origin'
        }).then(response => {
          if (!response.ok){
            throw new Error('Unable to load mission plans.');
          }
          return response.json();
        }).then(json => {
          this.setState({missions: json.missions || [], loading: false});
        }).catch(err => {
          this.setError(err.message);
          this.setState({loading: false});
        });
      }

      handleChange(field, event){
        const value = event.target.value;
        this.setState(prev => ({
          form: Object.assign({}, prev.form, {[field]: value})
        }));
      }

      handleFileChange(event){
        const files = event.target.files;
        if (files && files.length){
          this.pendingFile = files[0];
          this.setState({fileName: files[0].name});
        }else{
          this.pendingFile = null;
          this.setState({fileName: ''});
        }
      }

      resetForm(){
        this.pendingFile = null;
        if (this.fileInput){
          this.fileInput.value = '';
        }
        this.setState({
          editingId: null,
          form: {name: '', notes: '', captureDate: '', geometry: ''},
          fileName: ''
        });
      }

      handleSubmit(event){
        event.preventDefault();
        if (this.state.saving) return;

        const projectId = this.state.projectId;
        if (!projectId) return;

        const formData = new FormData();
        const { form } = this.state;
        formData.append('name', form.name || '');
        formData.append('notes', form.notes || '');
        formData.append('capture_date', form.captureDate || '');
        if (form.geometry){
          formData.append('geometry', form.geometry);
        }
        if (this.pendingFile){
          formData.append('plan_file', this.pendingFile);
        }

        const headers = {};
        const csrf = getCSRFToken();
        if (csrf) headers['X-CSRFToken'] = csrf;

        const requestInit = {
          method: this.state.editingId ? 'PATCH' : 'POST',
          body: formData,
          headers: headers,
          credentials: 'same-origin'
        };

        let url = `/api/plugins/mission_planner/project/${projectId}/missions`;
        if (this.state.editingId){
          url += `/${this.state.editingId}`;
        }

        this.setState({saving: true, error: ''});
        fetch(url, requestInit).then(response => {
          if (!response.ok){
            return response.json().catch(() => null).then(json => {
              throw new Error(json && json.error ? json.error : 'Unable to save mission plan.');
            });
          }
          return response.json();
        }).then(() => {
          this.pendingFile = null;
          if (this.fileInput){
            this.fileInput.value = '';
          }
          this.setState({saving: false, editingId: null, form: {name: '', notes: '', captureDate: '', geometry: ''}, fileName: ''});
          this.fetchMissions();
        }).catch(err => {
          this.setState({saving: false});
          this.setError(err.message);
        });
      }

      handleDelete(mission){
        if (!mission || this.state.deleting) return;
        if (!window.confirm('Delete this mission plan?')) return;

        const projectId = this.state.projectId;
        const headers = {};
        const csrf = getCSRFToken();
        if (csrf) headers['X-CSRFToken'] = csrf;

        this.setState({deleting: true, error: ''});
        fetch(`/api/plugins/mission_planner/project/${projectId}/missions/${mission.id}`, {
          method: 'DELETE',
          headers: headers,
          credentials: 'same-origin'
        }).then(response => {
          if (!response.ok && response.status !== 204){
            return response.json().then(json => {
              const msg = json && json.error ? json.error : 'Unable to delete mission plan.';
              throw new Error(msg);
            }).catch(() => {
              throw new Error('Unable to delete mission plan.');
            });
          }
        }).then(() => {
          this.setState({deleting: false});
          if (this.state.editingId === mission.id){
            this.resetForm();
          }
          this.fetchMissions();
        }).catch(err => {
          this.setState({deleting: false});
          this.setError(err.message);
        });
      }

      handleEdit(mission){
        if (!mission) return;
        const form = {
          name: mission.name || '',
          notes: mission.notes || '',
          captureDate: mission.capture_date || '',
          geometry: mission.source === 'manual' && mission.geometry ? JSON.stringify(mission.geometry, null, 2) : ''
        };
        this.pendingFile = null;
        if (this.fileInput){
          this.fileInput.value = '';
        }
        this.setState({editingId: mission.id, form: form, fileName: mission.file_name || ''});
      }

      downloadMission(mission){
        if (!mission || !mission.geometry) return;
        const content = JSON.stringify(mission.geometry, null, 2);
        const blob = new Blob([content], {type: 'application/geo+json'});
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        const baseName = sanitizeFileName(mission.name || 'mission');
        link.href = url;
        link.download = `${baseName}.geojson`;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        setTimeout(function(){ URL.revokeObjectURL(url); }, 0);
      }

      renderMissionTable(){
        const missions = this.state.missions || [];
        if (!missions.length){
          return h('div', {className: 'mission-planner-empty'}, 'No mission plans yet.');
        }

        const rows = missions.map(mission => {
          const dateLabel = formatDate(mission.capture_date);
          const sourceLabel = mission.source === 'upload' ? 'Upload' : 'Manual';
          const fileLabel = mission.file_name ? ` (${mission.file_name})` : '';
          const actions = h('div', {className: 'mission-planner-actions'}, [
            h('button', {
              key: 'download',
              type: 'button',
              className: 'btn btn-xs btn-default',
              onClick: () => this.downloadMission(mission)
            }, h('i', {className: 'fa fa-download'}), ' Download'),
            h('button', {
              key: 'dji',
              type: 'button',
              className: 'btn btn-xs btn-default',
              title: 'Make a flight for a DJI drone from this plan',
              onClick: () => this.setState({djiMission: mission, error: ''})
            }, h('i', {className: 'fa fa-plane'}), ' DJI flight'),
            h('button', {
              key: 'edit',
              type: 'button',
              className: 'btn btn-xs btn-primary',
              onClick: () => this.handleEdit(mission)
            }, h('i', {className: 'fa fa-edit'}), ' Edit'),
            h('button', {
              key: 'delete',
              type: 'button',
              className: 'btn btn-xs btn-danger',
              onClick: () => this.handleDelete(mission)
            }, h('i', {className: 'fa fa-trash'}), ' Delete')
          ]);
          return h('tr', {key: mission.id}, [
            h('td', null, mission.name || 'Untitled mission'),
            h('td', null, dateLabel),
            h('td', null, sourceLabel + fileLabel),
            h('td', null, mission.notes || ''),
            h('td', null, actions)
          ]);
        });

        return h('table', {className: 'mission-planner-table'}, [
          h('thead', {key: 'head'}, h('tr', null, [
            h('th', {key: 'name'}, 'Name'),
            h('th', {key: 'date'}, 'Capture Date'),
            h('th', {key: 'source'}, 'Source'),
            h('th', {key: 'notes'}, 'Notes'),
            h('th', {key: 'actions'}, 'Actions')
          ])),
          h('tbody', {key: 'body'}, rows)
        ]);
      }

      render(){
        if (!this.state.open){
          return null;
        }

        const chips = [
          h('span', {key: 'count', className: 'mission-planner-chip'}, `${this.state.missions.length} saved mission(s)`)];
        if (this.state.fileName){
          chips.push(h('span', {key: 'file', className: 'mission-planner-chip'}, `Attached file: ${this.state.fileName}`));
        }
        if (this.state.editingId){
          chips.push(h('span', {key: 'editing', className: 'mission-planner-chip'}, 'Editing existing mission'));
        }

        return h('div', {className: 'mission-planner-overlay'},
          h('div', {className: 'mission-planner-modal modal-content'}, [
            h('div', {className: 'mission-planner-header'}, [
              h('h4', {className: 'modal-title'}, 'Mission Planner'),
              h('button', {
                type: 'button',
                className: 'close',
                onClick: this.close,
                title: 'Close'
              }, '\u00d7')
            ]),
            this.state.djiMission ? h('div', {className: 'mission-planner-body'}, h(DJIExport, {
              projectId: this.state.projectId,
              mission: this.state.djiMission,
              onClose: () => this.setState({djiMission: null})
            })) : h('div', {className: 'mission-planner-body'}, [
              this.state.error ? h('div', {className: 'alert alert-danger'}, this.state.error) : null,
              h('form', {id: 'mission-planner-form', className: 'mission-planner-form', onSubmit: this.handleSubmit}, [
                h('div', {className: 'row'}, [
                  h('div', {className: 'col-sm-6'}, [
                    h('div', {className: 'form-group'}, [
                      h('label', null, 'Mission name'),
                      h('input', {
                        type: 'text',
                        className: 'form-control',
                        value: this.state.form.name,
                        onChange: (e) => this.handleChange('name', e),
                        placeholder: 'Survey name or flight path'
                      })
                    ])
                  ]),
                  h('div', {className: 'col-sm-6'}, [
                    h('div', {className: 'form-group'}, [
                      h('label', null, 'Capture date'),
                      h('input', {
                        type: 'date',
                        className: 'form-control',
                        value: this.state.form.captureDate,
                        onChange: (e) => this.handleChange('captureDate', e)
                      })
                    ])
                  ])
                ]),
                h('div', {className: 'form-group'}, [
                  h('label', null, 'Notes'),
                  h('textarea', {
                    className: 'form-control',
                    rows: 2,
                    value: this.state.form.notes,
                    onChange: (e) => this.handleChange('notes', e),
                    placeholder: 'Flight objectives, pilot, weather, etc.'
                  })
                ]),
                h('div', {className: 'form-group'}, [
                  h('label', null, 'Upload GeoJSON or KML'),
                  h('input', {
                    type: 'file',
                    accept: '.json,.geojson,.kml',
                    className: 'form-control',
                    ref: (ref) => { this.fileInput = ref; },
                    onChange: this.handleFileChange
                  })
                ]),
                h('div', {className: 'form-group'}, [
                  h('label', null, 'Or paste GeoJSON'),
                  h('textarea', {
                    className: 'form-control',
                    rows: 4,
                    value: this.state.form.geometry,
                    onChange: (e) => this.handleChange('geometry', e),
                    placeholder: '{ "type": "FeatureCollection", ... }'
                  })
                ]),
                h('div', {className: 'mission-planner-summary'}, chips)
              ]),
              h('div', {className: 'mission-planner-missions'}, [
                this.state.loading ? h('p', null, 'Loading missions…') : this.renderMissionTable()
              ])
            ]),
            h('div', {className: 'mission-planner-footer'}, [
              this.state.editingId && !this.state.djiMission ? h('button', {
                type: 'button',
                className: 'btn btn-link',
                onClick: this.resetForm
              }, 'New mission') : null,
              h('button', {
                type: 'button',
                className: 'btn btn-default',
                onClick: this.close
              }, 'Close'),
              this.state.djiMission ? null : h('button', {
                type: 'submit',
                form: 'mission-planner-form', // the button is outside of the form
                className: 'btn btn-primary',
                disabled: this.state.saving
              }, this.state.saving ? 'Saving…' : (this.state.editingId ? 'Update mission' : 'Save mission'))
            ])
          ])
        );
      }
    }

    class MissionPlannerButton extends React.Component{
      constructor(props){
        super(props);
        this.handleClick = this.handleClick.bind(this);
      }

      handleClick(){
        if (typeof this.props.onOpen === 'function'){
          this.props.onOpen(this.props.projectId);
        }
      }

      render(){
        return h('button', {
          type: 'button',
          className: 'btn btn-default btn-modern',
          onClick: this.handleClick
        }, [
          h('span', {className: 'btn-modern__icon', 'aria-hidden': 'true'},
            h('i', {className: 'fas fa-route'})
          ),
          h('span', {className: 'btn-modern__label hidden-xs'}, 'Mission Planner')
        ]);
      }
    }

    const managerRef = React.createRef();

    // This script can run before the page has a body, so wait for the first click
    function openPlanner(projectId){
      if (!managerRef.current){
        const container = document.createElement('div');
        container.id = 'mission-planner-root';
        document.body.appendChild(container);
        ReactDOM.render(h(MissionPlannerManager, {ref: managerRef}), container, () => managerRef.current.open(projectId));
      }else{
        managerRef.current.open(projectId);
      }
    }

    PluginsAPI.Dashboard.addNewTaskButton((args) => {
      if (!args || !args.projectId) return null;
      return React.createElement(MissionPlannerButton, {projectId: args.projectId, onOpen: openPlanner});
    });
  }).catch(function(err){
    console.error('Mission Planner plugin failed to initialize:', err);
  });
})();
