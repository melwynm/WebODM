// Calculations of the terrain panel, without any interface

export const SERIES = [
  { key: 'dsm', color: '#338ced' },
  { key: 'design', color: '#e76624' },
  { key: 'dtm', color: '#00a888' }
];

const isNumber = v => typeof v === 'number' && isFinite(v);

// Designs of the project that have heights
export const comparable = overlays => (overlays || []).filter(o => o.details && o.details.has_heights);

export const heightLayers = overlay => (((overlay || {}).details || {}).layers || []).filter(l => l.has_heights);

// @return {Number} or null when the text is not a number
export const parseMeters = value => {
  const v = parseFloat(String(value).replace(',', '.'));
  return isFinite(v) ? v : null;
};

// Round steps for an axis
export const ticks = (min, max, count) => {
  const span = max - min;
  if (!(span > 0)) return [min];
  const raw = span / count;
  const power = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 5, 10].map(m => m * power).find(s => s >= raw * 0.999);
  const result = [];
  for (let i = Math.ceil(min / step - 1e-9); i * step <= max + step * 1e-9; i++) result.push(parseFloat((i * step).toPrecision(12)));
  return result;
};

export const heightRange = profile => {
  let min = Infinity, max = -Infinity;
  SERIES.forEach(({ key }) => (profile[key] || []).forEach(v => {
    if (!isNumber(v)) return;
    min = Math.min(min, v);
    max = Math.max(max, v);
  }));
  if (min > max) return null;
  const margin = Math.max((max - min) * 0.08, 0.1);
  return [min - margin, max + margin];
};

// SVG path, interrupted where there is no height
export const linePath = (distances, heights, x, y) => {
  let pen = false;
  let path = '';
  distances.forEach((d, i) => {
    if (!isNumber(heights[i])){
      pen = false;
      return;
    }
    path += `${pen ? 'L' : 'M'}${x(d).toFixed(1)},${y(heights[i]).toFixed(1)}`;
    pen = true;
  });
  return path;
};

export const nearestIndex = (distances, d) => {
  let best = 0;
  distances.forEach((v, i) => {
    if (Math.abs(v - d) < Math.abs(distances[best] - d)) best = i;
  });
  return best;
};

// Terrain compared with the design: the ground model when there is one
export const terrainKey = profile => profile.dtm && profile.dtm.some(isNumber) ? 'dtm' : 'dsm';

export const differenceAt = (profile, i) => {
  const terrain = (profile[terrainKey(profile)] || [])[i];
  const design = (profile.design || [])[i];
  return isNumber(terrain) && isNumber(design) ? terrain - design : null;
};

export const profileCSV = profile => {
  const keys = SERIES.map(s => s.key).filter(key => profile[key]);
  const withDifference = !!profile.design;
  const header = ['distance_m', 'longitude', 'latitude'].concat(keys.map(k => `${k}_m`), withDifference ? [`${terrainKey(profile)}_minus_design_m`] : []);
  const rows = profile.distances.map((d, i) => {
    const row = [d, ...profile.positions[i]].concat(keys.map(k => profile[k][i]));
    if (withDifference){
      const difference = differenceAt(profile, i);
      row.push(difference === null ? null : Math.round(difference * 1000) / 1000);
    }
    return row.map(v => v === null || v === undefined ? '' : v).join(',');
  });
  return [header.join(',')].concat(rows).join('\n') + '\n';
};

const csvText = value => {
  const text = String(value === null || value === undefined ? '' : value);
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
};

export const comparisonCSV = (result, settings) => {
  const rows = [
    ['survey', settings.survey],
    ['design', settings.design],
    ['design_layer', settings.layer || 'all'],
    ['survey_surface', settings.surface],
    ['survey_heights', settings.heights],
    ['design_offset_m', settings.offset],
    ['ignored_difference_m', result.tolerance],
    ['cut_m3', result.cut],
    ['fill_m3', result.fill],
    ['net_m3', result.net],
    ['area_m2', result.area],
    ['compared_area_m2', result.compared_area],
    ['cut_area_m2', result.cut_area],
    ['fill_area_m2', result.fill_area],
    ['highest_above_design_m', result.highest],
    ['lowest_below_design_m', result.lowest],
    ['cell_size_m', result.cell_size]
  ];
  return 'name,value\n' + rows.map(row => row.map(csvText).join(',')).join('\n') + '\n';
};
