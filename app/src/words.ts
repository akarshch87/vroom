// vroom's mood words. Picked at random per run, but the same run always gets the same word, so it doesn't flicker.
export const praise = ['Yippee!', 'Wowzers!', 'Zoinks!', 'Woohoo!', 'Holy moly!', 'Hot diggity!', 'Yahoo!', 'Jeepers!', 'Golly!', 'Wheee!'];
export const oops = ['Damn.', 'Fuck.', 'Shucks.'];

/** One word from the list for this seed (usually the run's key). */
export function word(list: string[], seed: string) {
  let hash = 2166136261;
  for (let i = 0; i < seed.length; i++) hash = Math.imul(hash ^ seed.charCodeAt(i), 16777619);
  return list[(hash >>> 0) % list.length];
}
