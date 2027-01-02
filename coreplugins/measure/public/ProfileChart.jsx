import React from 'react';
import PropTypes from 'prop-types';
import { _ } from 'webodm/classes/gettext';
import { unitSystem } from 'webodm/classes/Units';
import { SERIES, ticks, heightRange, linePath, nearestIndex, differenceAt } from './terrain';

const HEIGHT = 220;
const MARGIN = { top: 12, right: 16, bottom: 26, left: 58 };

export const seriesLabel = key => ({
  dsm: _("Survey surface (DSM)"),
  dtm: _("Survey ground (DTM)"),
  design: _("Design")
})[key];

export default class ProfileChart extends React.Component {
  static propTypes = {
    profile: PropTypes.object.isRequired,
    onHover: PropTypes.func.isRequired // index of the position, or null
  }

  constructor(props){
    super(props);
    this.state = { width: 640, index: null };
  }

  componentDidMount(){
    this.measure();
    window.addEventListener('resize', this.measure);
  }

  componentDidUpdate(prevProps){
    if (prevProps.profile !== this.props.profile) this.hover(null);
  }

  componentWillUnmount(){
    window.removeEventListener('resize', this.measure);
    this.props.onHover(null);
  }

  measure = () => {
    const width = this.dom ? this.dom.clientWidth : 0;
    if (width > 0 && width !== this.state.width) this.setState({ width });
  }

  hover = index => {
    if (index === this.state.index) return;
    this.setState({ index });
    this.props.onHover(index);
  }

  handleMove = e => {
    const { distances } = this.props.profile;
    const rect = e.currentTarget.getBoundingClientRect();
    const plot = rect.width - MARGIN.left - MARGIN.right;
    const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left - MARGIN.left) / plot));
    this.hover(nearestIndex(distances, ratio * distances[distances.length - 1]));
  }

  handleKey = e => {
    const last = this.props.profile.distances.length - 1;
    const { index } = this.state;
    const steps = { ArrowLeft: -1, ArrowRight: 1, PageDown: -20, PageUp: 20 };
    let next = null;
    if (steps[e.key]) next = Math.min(last, Math.max(0, (index === null ? 0 : index) + steps[e.key]));
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = last;
    if (next === null) return;
    e.preventDefault();
    e.stopPropagation();
    this.hover(next);
  }

  render(){
    const { profile } = this.props;
    const { width, index } = this.state;
    const { distances } = profile;
    const us = unitSystem();
    const range = heightRange(profile);
    if (!range) return null;

    const series = SERIES.filter(s => profile[s.key] && profile[s.key].some(v => v !== null));
    const total = distances[distances.length - 1];
    const right = width - MARGIN.right, bottom = HEIGHT - MARGIN.bottom;

    // The axes are round in the units of the user
    const unit = us.elevation(1);
    const x = d => MARGIN.left + d / total * (right - MARGIN.left);
    const y = h => bottom - (h - range[0]) / (range[1] - range[0]) * (bottom - MARGIN.top);
    const yTicks = ticks(range[0] * unit.value, range[1] * unit.value, 4);
    const xTicks = ticks(0, total * unit.value, Math.max(2, Math.floor(width / 110)));

    const meters = v => v === null || v === undefined ? "–" : us.elevation(v).toString({ precision: 2 });
    const difference = index === null ? null : differenceAt(profile, index);
    const tooltipLeft = index === null ? 0 : x(distances[index]);

    return (<div className="profile-chart" ref={dom => { this.dom = dom; }}>
      <div className="legend">
        {series.map(s => <span key={s.key}><i style={{ background: s.color }}></i>{seriesLabel(s.key)}</span>)}
      </div>
      <svg width={width} height={HEIGHT} tabIndex="0" role="img"
           aria-label={_("Elevation profile. Use the arrow keys to read the heights.")}
           onPointerMove={this.handleMove} onPointerLeave={() => this.hover(null)}
           onKeyDown={this.handleKey} onBlur={() => this.hover(null)}>
        {yTicks.map(t => <g key={t}>
          <line className="grid" x1={MARGIN.left} x2={right} y1={y(t / unit.value)} y2={y(t / unit.value)} />
          <text x={MARGIN.left - 8} y={y(t / unit.value) + 4} textAnchor="end">{t}</text>
        </g>)}
        {xTicks.map(t => <text key={t} x={x(t / unit.value)} y={HEIGHT - 8} textAnchor="middle">{t}</text>)}
        <line className="axis" x1={MARGIN.left} x2={right} y1={bottom} y2={bottom} />
        <text x={4} y={MARGIN.top + 2}>{unit.unit.abbr}</text>
        {series.map(s => <path key={s.key} d={linePath(distances, profile[s.key], x, y)} stroke={s.color} />)}
        {index !== null && <g>
          <line className="crosshair" x1={x(distances[index])} x2={x(distances[index])} y1={MARGIN.top} y2={bottom} />
          {series.filter(s => profile[s.key][index] !== null).map(s =>
            <circle key={s.key} cx={x(distances[index])} cy={y(profile[s.key][index])} r="4.5" fill={s.color} />)}
        </g>}
      </svg>
      {index !== null && <div className="profile-tooltip" style={tooltipLeft > width / 2 ? { right: width - tooltipLeft + 12 } : { left: tooltipLeft + 12 }}>
        <div>{_("Distance:")} {meters(distances[index])}</div>
        {series.map(s => <div key={s.key}><i style={{ background: s.color }}></i><strong>{meters(profile[s.key][index])}</strong> {seriesLabel(s.key)}</div>)}
        {difference !== null && <div><strong>{meters(Math.abs(difference))}</strong> {difference >= 0 ? _("above the design") : _("below the design")}</div>}
      </div>}
    </div>);
  }
}
