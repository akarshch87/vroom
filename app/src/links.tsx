// Turn and run names inside a sentence ("T9", "Turn 9", "run 12") become buttons, so every one you read is clickable.
import type { ReactNode } from 'react';

const TOKEN = /\b(?:T(\d{1,3})|[Tt]urn (\d{1,3})|S(\d{1,3})|[Rr]un (\d{1,4}))\b/g;
export type LinkTargets = { turn?: (number: number) => void; straight?: (number: number) => void; run?: (number: number) => void };

export function Linked({ text, to }: { text: string; to: LinkTargets }) {
  const parts: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(TOKEN)) {
    const [whole, t, turnWord, s, run] = match;
    const turn = t ?? turnWord;
    const action = turn != null && to.turn ? () => to.turn!(Number(turn))
      : s != null && to.straight ? () => to.straight!(Number(s))
      : run != null && to.run ? () => to.run!(Number(run)) : undefined;
    if (!action) continue;
    parts.push(text.slice(last, match.index));
    parts.push(<button type="button" className="text-link" key={match.index} onClick={action}>{whole}</button>);
    last = match.index! + whole.length;
  }
  parts.push(text.slice(last));
  // One inline wrapper, so a list item laid out as flex or grid still reads as a single sentence.
  return <span className="linked-text">{parts}</span>;
}
