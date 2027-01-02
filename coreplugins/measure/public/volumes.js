// Pure helpers of the measuring tool: no map, no React

// The volume endpoint answers an object {cut, fill, net}; older results
// (and cached answers of older workers) are a single number, the net volume
export function parseVolume(output){
  if (output === null || output === undefined) return null;

  if (typeof output === "object"){
    const cut = parseFloat(output.cut),
          fill = parseFloat(output.fill);
    if (isNaN(cut) || isNaN(fill)) return null;
    return { cut, fill, net: cut - fill, split: true };
  }

  const net = parseFloat(output);
  if (isNaN(net)) return null;
  return { cut: null, fill: null, net, split: false };
}

// Tonnes per cubic meter, or null when nothing usable was typed
export function parseDensity(text){
  if (text === null || text === undefined) return null;
  const density = parseFloat(String(text).replace(",", "."));
  if (isNaN(density) || !isFinite(density) || density <= 0) return null;
  return density;
}

// Weight of the material above the base
export function tonnage(volume, density){
  if (!volume || density === null || density === undefined) return null;
  const amount = volume.split ? volume.cut : Math.abs(volume.net);
  if (amount === null || isNaN(amount)) return null;
  return amount * density;
}

export function formatTonnes(t){
  if (t === null || t === undefined || isNaN(t)) return "";
  const rounded = (Math.round(t * 100) / 100).toString().split(".");
  rounded[0] = rounded[0].replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${rounded.join(".")} t`;
}

// What is sent to /api/projects/<id>/measurements/: always metric
export function measurementPayload({ name, taskId, geometry, featureType, length, area, volume, baseMethod, density }){
  const payload = {
    name,
    task: taskId || null,
    geometry,
    length_m: featureType === "Point" ? null : length,
    area_m2: featureType === "Polygon" ? area : null,
    cut_m3: null,
    fill_m3: null,
    net_m3: null,
    base_method: "",
    density_t_m3: null
  };

  if (featureType === "Polygon" && volume){
    payload.base_method = baseMethod || "";
    payload.net_m3 = volume.net;
    if (volume.split){
      payload.cut_m3 = volume.cut;
      payload.fill_m3 = volume.fill;
      payload.density_t_m3 = density === undefined ? null : density;
    }
  }

  return payload;
}
