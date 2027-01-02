import { comparable, heightLayers, parseMeters, ticks, heightRange, linePath, nearestIndex, differenceAt, profileCSV, comparisonCSV } from '../../../../../coreplugins/measure/public/terrain';

const profile = {
  distances: [0, 10, 20, 30],
  positions: [[57, -20], [57.1, -20], [57.2, -20], [57.3, -20]],
  dsm: [50, 51, null, 53],
  design: [null, 50, 50, 54]
};

describe('measure plugin terrain', () => {
  it('offers only designs and layers with heights', () => {
    const overlay = {id: 2, details: {has_heights: true, layers: [{name: 'A', has_heights: true}, {name: 'B', has_heights: false}]}};
    expect(comparable([{id: 1}, {id: 3, details: {has_heights: false}}, overlay])).toEqual([overlay]);
    expect(heightLayers(overlay).map(l => l.name)).toEqual(['A']);
    expect(heightLayers(undefined)).toEqual([]);
  });

  it('reads meters typed with a comma or a point', () => {
    expect(parseMeters('1,25')).toBe(1.25);
    expect(parseMeters('-0.5')).toBe(-0.5);
    expect(parseMeters('')).toBeNull();
  });

  it('makes round axis steps', () => {
    expect(ticks(48.3, 53.2, 4)).toEqual([50, 52]);
    expect(ticks(0, 0.35, 4)).toEqual([0, 0.1, 0.2, 0.3]);
    expect(ticks(5, 5, 4)).toEqual([5]);
  });

  it('interrupts the line where there is no height', () => {
    expect(linePath(profile.distances, profile.dsm, v => v, v => v)).toBe('M0.0,50.0L10.0,51.0M30.0,53.0');
    expect(heightRange(profile)[0]).toBeCloseTo(49.68);
    expect(heightRange({dsm: [null]})).toBeNull();
    expect(nearestIndex(profile.distances, 14)).toBe(1);
  });

  it('compares the ground with the design, or the surface without a ground model', () => {
    expect(differenceAt(profile, 1)).toBe(1);
    expect(differenceAt(profile, 3)).toBe(-1);
    expect(differenceAt(profile, 0)).toBeNull();
    expect(differenceAt({...profile, dtm: [49, 49, 49, 49]}, 1)).toBe(-1);
  });

  it('exports spreadsheets', () => {
    const rows = profileCSV(profile).trim().split('\n');
    expect(rows[0]).toBe('distance_m,longitude,latitude,dsm_m,design_m,dsm_minus_design_m');
    expect(rows[2]).toBe('10,57.1,-20,51,50,1');
    expect(rows[3]).toBe('20,57.2,-20,,50,');
    expect(comparisonCSV({cut: 12.5}, {design: 'Pad "A", rev 2', survey: 'May'})).toContain('design,"Pad ""A"", rev 2"\n');
  });
});
