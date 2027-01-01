// How each kind of part is said. {key} is a live quantity; `main` holds what the part must do, `tail` the finer points.
// Anything the catalog lists that a template leaves out is added at the end, so a new input is never hidden.
import { exact, shown, shownUnit, unit } from './format.js';

const T = {
  clamp: { main: 'A C-clamp that opens {opening_mm}, reaches {throat_mm} in and squeezes with {force_n}', tail: 'Tightened by hand with {hand_torque_nm} of torque, and cut from {frame_material}' },
  stage: { main: 'A two-axis stage with {x_travel_mm} by {y_travel_mm} of travel, carrying {payload_kg} at {max_speed_mm_s}',
    tail: 'Speeding up at {accel_mm_s2}, pushed back by {process_force_n}, in steps of {resolution_mm}, with motors {required_margin} as strong as needed' },
  spring: { main: 'A compression spring that pushes {force_n} at {deflection_mm} and fits a {max_od_mm} hole', tail: 'Held between {end_support}, leaving {min_id_mm} clear inside for a rod' },
  shaft_bearing: { main: 'A shaft on two bearings {span_mm} apart, carrying {radial_load_n} at {rpm} for {required_life_h}',
    tail: 'Turning against {torque_nm}, loaded {load_position} of the way along, at least {min_bore_mm} thick, in {shaft_material}' },
  screw_jack: { main: 'A screw jack that lifts {load_n} through {stroke_mm} at {speed_mm_s}', tail: 'With the screw {end_condition}, and its thread {lubrication}' },
  spur_gear: { main: 'A {ratio} gear pair for {torque_nm} at {pinion_rpm}', tail: 'Built for {design_factor} the load, in {material}' },
  pressure_vessel: { main: 'A pressure tube for {pressure_mpa}, {inner_diameter_mm} inside and {length_mm} long', tail: 'Built for {yield_factor} the pressure, with walls at least {min_wall_mm} thick, in {material}' },
  vest: { main: 'A sleeveless vest for a {chest_mm} chest, {length_mm} long', tail: 'In {colour} {material}, with a {neckline} neckline {neck_drop_mm} deep, {shoulder_mm} across the shoulders, {waist_mm} at the waist and {hip_mm} at the hips, {ease_mm} of room at the chest, and {allowance_mm} seams cut from a {width_mm} width' },
  skirt: { main: 'An A-line skirt for a {waist_mm} waist, {length_mm} long', tail: 'In {colour} {material}, for {hip_mm} hips, with {ease_mm} of room there and {waist_ease_mm} at the waist, an extra flare of {flare_mm}, and {allowance_mm} seams cut from a {width_mm} width' },
  shaft_key: { main: 'A key for a {shaft_diameter_mm} shaft, carrying {torque_nm} in a {hub_length_mm} hub', tail: 'Built for {safety_factor} the load, with a key at least {min_key_length_mm} long' },
};

/** what a quantity says when 0 means it isn't there */
const OFF = { process_force_n: 'nothing', resolution_mm: 'any size', min_id_mm: 'nothing', torque_nm: 'nothing', min_key_length_mm: 'any length', flare_mm: 'nothing' };
export const offWord = (i, v) => (v === 0 && (i.zero || i.key === 'flare_mm') ? OFF[i.key] || i.zero : '');

const split = (text) => text.split(/(\{\w+\})/).filter(Boolean).map((t) => (t[0] === '{' ? { key: t.slice(1, -1) } : { text: t }));
const low = (t) => (/^[A-Z][a-z]/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t);

function listed(inputs, lead) {
  const out = [];
  inputs.forEach((i, n) => {
    const join = n === 0 ? lead : n === inputs.length - 1 ? ' and ' : ', ';
    out.push({ text: `${join}${low(i.label)} ` }, { key: i.key });
  });
  return out;
}

/** -> {main: [token], tail: [token]} where a token is {text} or {key} */
export function compose(verb, title, inputs) {
  const t = T[verb], by = new Map(inputs.map((i) => [i.key, i]));
  if (!t) {
    const first = inputs.filter((i) => i.required), rest = inputs.filter((i) => !i.required);
    const lead = first.length ? first : rest, tail = first.length ? rest : [];
    const name = title || 'Part';
    return { main: [{ text: `${/^[aeiou]/i.test(name) ? 'An' : 'A'} ${low(name)}` }, ...listed(lead, ' with ')], tail: tail.length ? listed(tail, 'With ') : [] };
  }
  const main = split(t.main), tail = split(t.tail);
  const ok = (toks) => toks.every((k) => !k.key || by.has(k.key));
  if (!ok(main)) return compose(null, title, inputs);
  const shown = new Set([...main, ...tail].map((k) => k.key));
  const extra = inputs.filter((i) => !shown.has(i.key));
  const good = drop(tail, by);
  return { main, tail: [...good, ...listed(extra, good.length ? ', with ' : 'With ')] };
}

/** leave out the clauses whose input this version of the catalog doesn't have */
function drop(toks, by) {
  const out = [];
  for (const t of toks) { if (t.key && !by.has(t.key)) { out.pop(); continue; } out.push(out.length || !t.text ? t : { text: t.text.replace(/^[\s,]*(?:and\s)?(.)/, (_, c) => c.toUpperCase()) }); }
  return out;
}

/** the words after a number */
export function unitText(input) {
  if (input.type === 'choice') return '';
  return unit(shownUnit(input));
}

export function choiceLabel(input, v) {
  return low((input.choices || []).find((c) => c.value === v)?.label ?? String(v));
}

/** the sentence as plain text, kept as the request of an edited run */
export function plainSentence(verb, title, inputs, only = 'main') {
  const by = new Map(inputs.map((i) => [i.key, i])), c = compose(verb, title, inputs);
  const say = (t) => { if (t.text) return t.text; const i = by.get(t.key); return i.type === 'choice' ? choiceLabel(i, i.value) : offWord(i, i.value) || [exact(shown(i, i.value)), unitText(i)].filter(Boolean).join(' '); };
  return (only === 'all' ? [...c.main, ...(c.tail.length ? [{ text: '. ' }, ...c.tail] : [])] : c.main).map(say).join('');
}
