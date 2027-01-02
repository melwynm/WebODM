import { parseVolume, parseDensity, tonnage, formatTonnes, measurementPayload } from '../../../../../coreplugins/measure/public/volumes';

describe('measure plugin volumes', () => {
  it('keeps cut and fill apart', () => {
    expect(parseVolume({cut: 10, fill: 4, net: 6})).toEqual({cut: 10, fill: 4, net: 6, split: true});
  });

  it('reads the single number of older workers', () => {
    expect(parseVolume("6.5")).toEqual({cut: null, fill: null, net: 6.5, split: false});
    expect(parseVolume({})).toBeNull();
    expect(parseVolume(null)).toBeNull();
  });

  it('reads densities', () => {
    expect(parseDensity("1,6")).toBe(1.6);
    expect(parseDensity("0")).toBeNull();
    expect(parseDensity("")).toBeNull();
    expect(parseDensity("abc")).toBeNull();
  });

  it('weighs the material above the base', () => {
    expect(tonnage(parseVolume({cut: 10, fill: 4}), 1.6)).toBe(16);
    expect(tonnage(parseVolume(5), 2)).toBe(10);
    expect(tonnage(null, 2)).toBeNull();
    expect(tonnage(parseVolume({cut: 10, fill: 4}), null)).toBeNull();
    expect(formatTonnes(12345.678)).toBe("12,345.68 t");
  });

  it('builds what is saved with the project', () => {
    expect(measurementPayload({
      name: 'a', taskId: 't', geometry: {type: 'Polygon'}, featureType: 'Polygon',
      length: 4, area: 1, volume: parseVolume({cut: 10, fill: 4}), baseMethod: 'plane', density: 2
    })).toEqual({
      name: 'a', task: 't', geometry: {type: 'Polygon'}, length_m: 4, area_m2: 1,
      cut_m3: 10, fill_m3: 4, net_m3: 6, base_method: 'plane', density_t_m3: 2
    });

    const line = measurementPayload({name: 'a', geometry: {}, featureType: 'LineString', length: 4, area: 0, volume: false});
    expect(line.area_m2).toBeNull();
    expect(line.cut_m3).toBeNull();
    expect(line.length_m).toBe(4);
    expect(line.task).toBeNull();
  });
});
